import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assessment import Assessment
from app.catalog import Topic
from app.database import utcnow
from app.main import app
from app.manage import create_admin
from app.partner import Partner
from app.schemas import Register
from app.series import SeriesReview, SeriesVersion

ROOT = "http://testserver/api/v1/partner"


def data(response, status=200):
    assert response.status_code == status, response.text[:300]
    return response.json()["data"]


@pytest.fixture
def ready(author):
    c = author
    data(c.patch(c.section, json={"expected_question_count": 2}))
    data(c.patch(c.test, json={"expected_question_count": 2}))
    result = data(c.post(c.url, json={"question_ids": [c.b, c.a]}), 201)
    c.link = ROOT + "/test-questions/" + str(result["items"][0]["id"])
    return c


@pytest.fixture
def review(ready):
    c = ready
    with Session(c.conn, join_transaction_mode="create_savepoint") as db:
        c.admin_id = create_admin(db, Register(name="Reviewer", mobile="9988776655",
            email="review@example.com", password="Demo@123", confirm_password="Demo@123")).id
        db.commit()
    login = data(c.post("http://testserver/api/v1/admin/auth/login",
                        json={"identifier": "review@example.com", "password": "Demo@123"}))
    c.admin = {"Authorization": "Bearer " + login["access_token"]}
    c.queue = "http://testserver/api/v1/admin/test-series"
    c.detail = f"{c.queue}/{c.sid}"
    return c


def reject(c):
    return data(c.patch(c.detail + "/reject", headers=c.admin,
                        json={"reason": "Please correct the instructions"}))


def test_incomplete_series(author):
    c = author
    report = data(c.get(c.series + "/validate"))
    assert not report["can_submit"] and report["invalid_tests"] == 1
    assert any(e.get("section_id") and "found 0" in e["message"] for e in report["errors"])
    assert data(c.post(c.series + "/submit"), 422) == report
    assert data(c.get(c.series + "/review-history")) == []
    assert data(c.get(c.series))["status"] == "draft"
    data(c.delete(c.section))
    assert data(c.post(c.series + "/submit"), 422)["invalid_tests"] == 1
    data(c.delete(c.test))
    assert data(c.post(c.series + "/submit"), 422)["total_tests"] == 0


def test_approval_lock_and_history(review):
    c = review
    assert c.post(c.series + "/resubmit").status_code == 409
    assert data(c.get(c.series + "/validate"))["can_submit"]
    submitted = data(c.post(c.series + "/submit"))
    assert submitted["status"] == "pending_review" and submitted["submitted_at"]
    assert data(c.get(c.series))["submitted_at"]
    assert not data(c.get(c.series + "/validate"))["can_submit"]
    for endpoint in ["/submit", "/resubmit"]:
        assert c.post(c.series + endpoint).status_code == 409
    for url, changes in [(c.series, {"title": "New"}), (c.test, {"title": "New"}),
                         (c.section, {"title": "New"}), (c.link, {"marks": 5})]:
        assert c.patch(url, json=changes).status_code == c.delete(url).status_code == 409
    assert len(data(c.get(c.series + "/review-history"))) == 1
    reject(c)
    assert c.post(c.series + "/submit").status_code == 409
    data(c.patch(c.test, json={"instructions": "Read each question."}))
    assert data(c.get(c.series + "/validate"))["action"] == "resubmit"
    data(c.delete(c.link))
    assert c.post(c.series + "/resubmit").status_code == 422
    assert data(c.get(c.series))["status"] == "rejected"
    data(c.post(c.url, json={"question_ids": [c.b]}), 201)
    assert data(c.post(c.series + "/resubmit"))["status"] == "pending_review"
    events = data(c.get(c.series + "/review-history"))
    assert [e["action"] for e in events] == ["submit", "reject", "resubmit"]
    assert events[1]["reason"] == "Please correct the instructions"
    result = data(c.patch(c.detail + "/approve", headers=c.admin))
    assert result["status"] == data(c.get(c.series))["status"] == "approved"
    assert c.patch(c.test, json={"title": "Change"}).status_code == 409
    assert c.patch(c.detail + "/approve", headers=c.admin).status_code == 409
    assert c.patch(c.detail + "/reject", headers=c.admin, json={"reason": "Late"}).status_code == 409
    events = data(c.get(c.series + "/review-history"))
    assert [e["action"] for e in events] == ["submit", "reject", "resubmit", "approve"]
    for event in events[1::2]:
        assert c.conn.scalar(select(SeriesReview.action_by).filter_by(id=event["id"])) == c.admin_id


def test_snapshot_preview(ready):
    c = ready
    data(c.patch(c.link, json={"marks": 3.5}))
    data(c.patch(ROOT + f"/questions/{c.b}", json={"correct_option": "B"}))
    data(c.post(c.series + "/submit"))
    result = data(c.get(c.series + "/preview"))
    test = result["tests"][0]
    assert test["assigned_marks"] == 5.5 and test["assigned_questions"] == 2
    items = test["sections"][0]["questions"]
    assert [q["question_id"] for q in items] == [c.b, c.a]
    assert items[0]["question"]["correct_option"] == "A" and items[0]["version"] == 1
    assert "thumbnail_key" not in result


def test_recheck_timers_and_catalog(ready):
    c = ready
    data(c.patch(c.section, json={"duration_minutes": 40}))
    data(c.patch(c.test, json={"sectional_timer_enabled": True}))
    report = data(c.post(c.series + "/submit"), 422)
    assert "minutes" in report["errors"][0]["message"]
    data(c.patch(c.section, json={"duration_minutes": 60}))
    assert data(c.get(c.series + "/validate"))["can_submit"]
    c.conn.execute(Topic.__table__.update().where(Topic.id == c.topic).values(is_active=False))
    errors = data(c.post(c.series + "/submit"), 422)["errors"]
    assert {e["question_id"] for e in errors} == {c.a, c.b}


def test_closed_schedule_and_inactive_question(ready):
    c = ready
    now = utcnow()
    c.conn.execute(Assessment.__table__.update().where(Assessment.series_version_id.in_(
        select(SeriesVersion.id).where(SeriesVersion.series_id == c.sid))).values(
        test_type="scheduled", start_at=now - timedelta(days=2), end_at=now - timedelta(days=1)))
    data(c.patch(ROOT + f"/questions/{c.a}/deactivate"))
    errors = data(c.post(c.series + "/submit"), 422)["errors"]
    assert any("closed" in e["message"] for e in errors)
    assert any(e.get("question_id") == c.a for e in errors)


def test_private_series_access(ready):
    c = ready
    original = c.headers["Authorization"]
    other = c.account("review-other@example.com", "9988776655")
    routes = [("GET", "/validate"), ("GET", "/preview"), ("GET", "/review-history"),
              ("POST", "/submit"), ("POST", "/resubmit")]

    def verify(status):
        for method, suffix in routes:
            assert c.request(method, c.series + suffix).status_code == status

    verify(404)
    c.conn.execute(Partner.__table__.update().where(Partner.id == other).values(status="suspended"))
    verify(403)
    c.headers.pop("Authorization")
    verify(401)
    c.headers["Authorization"] = original
    data(c.delete(c.series))
    verify(404)


def test_admin_queue_and_details(review):
    c = review
    assert c.patch(c.detail + "/approve", headers=c.admin).status_code == 409
    data(c.post(c.series + "/submit"))
    detail = data(c.get(c.detail, headers=c.admin))
    assert detail["partner"]["id"] == c.pid
    assert detail["tests"] == data(c.get(c.series + "/preview"))["tests"]
    assert c.get(c.detail + "?image_id=999999", headers=c.admin).status_code == 404
    params = dict(status="pending_review", page_size=1, q=detail["series_code"])
    page = data(c.get(c.queue, headers=c.admin, params=params))
    assert page["total"] == 1 and page["items"][0]["id"] == c.sid
    for key, value in [("status", "approved"), ("page", 2)]:
        assert not data(c.get(c.queue, headers=c.admin, params=params | {key: value}))["items"]
    for body in [{}, {"reason": "   "}, {"reason": "a" * 1001}]:
        assert c.patch(c.detail + "/reject", headers=c.admin, json=body).status_code == 422
    reject(c)
    data(c.delete(c.series))
    assert c.get(c.detail, headers=c.admin).status_code == 404
    assert c.patch(c.detail + "/approve", headers=c.admin).status_code == 404


def test_admin_review_permissions(review):
    c = review
    data(c.post(c.series + "/submit"))
    for status in (403, 401):
        if status == 401:
            c.headers.pop("Authorization")
        assert c.get(c.queue).status_code == c.get(c.detail).status_code == status
        assert c.patch(c.detail + "/approve").status_code == status
        assert c.patch(c.detail + "/reject", json={"reason": "Invalid"}).status_code == status


def test_approval_rechecks_eligibility(review):
    c = review
    data(c.post(c.series + "/submit"))
    partner = Partner.__table__.update().where(Partner.id == c.pid)
    c.conn.execute(partner.values(status="suspended"))
    assert c.patch(c.detail + "/approve", headers=c.admin).status_code == 409
    c.conn.execute(partner.values(status="approved"))
    c.conn.execute(Topic.__table__.update().where(Topic.id == c.topic).values(is_active=False))
    assert data(c.patch(c.detail + "/approve", headers=c.admin), 422)["errors"]
    assert len(data(c.get(c.series + "/review-history"))) == 1
    assert reject(c)["status"] == "rejected"


def test_postman_submission(ready, review):
    operations = {(verb, path) for path, methods in app.openapi()["paths"].items()
                  for verb, op in methods.items() if "Partner series submission" in op.get("tags", [])}
    assert len(operations) == 5
    path = Path(__file__).resolve().parents[1] / "series-submission.postman_collection.json"
    for item in json.loads(path.read_text())["item"]:
        request = item["request"]
        route = request["url"].replace("{{base_url}}", "/api/v1").replace(
            "{{rejected_series_id}}", "{series_id}").replace("{{series_id}}", "{series_id}")
        if route.endswith("/resubmit"):
            reject(ready)
            data(ready.patch(ready.test, json={"instructions": "Revised"}))
        data(ready.request(request["method"], "http://testserver" + route.format(series_id=ready.sid)))
        operations.remove((request["method"].lower(), route))
    assert not operations
