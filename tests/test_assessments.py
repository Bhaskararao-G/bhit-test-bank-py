import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.assessment import Assessment
from app.main import app
from app.partner import Partner
from app.series import SeriesVersion

ROOT = "http://testserver/api/v1/partner"
SERIES = ROOT + "/test-series"
TESTS = ROOT + "/tests"
MOCK = dict(title="Mock exam", test_type="mock", duration_minutes=60,
            expected_question_count=100, instructions="Answer all questions.",
            negative_marking_enabled=True, default_negative_marks=0.25, default_marks=1,
            shuffle_options=True, shuffle_questions=True, sectional_timer_enabled=True,
            max_attempts=3, display_order=2, answer_review_visibility="after_submission")


def data(response, status=200):
    assert response.status_code == status, response.text[:400]
    return response.json()["data"]


@pytest.fixture
def writer(approved_partner):
    c = approved_partner
    c.payload = dict(title="IBPS PO", exam_id=c.exam_id, stage_id=c.stage_id,
                     language_ids=c.language_ids, access_type="paid", price=199, validity_days=90)
    c.sid = data(c.post(SERIES, json=c.payload), 201)["id"]
    c.series = SERIES + "/" + str(c.sid)
    c.collection = c.series + "/tests"
    return c


def counts(c, expected):
    for suffix in ["", "/summary"]:
        item = data(c.get(c.series + suffix))
        assert (item["total_tests"], item["total_questions"]) == expected


def schedule():
    start = datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(days=1)
    return dict(test_type="scheduled", start_at=start.isoformat(),
                end_at=(start + timedelta(hours=2)).isoformat(),
                result_visibility="after_test_end", answer_review_visibility="after_test_end")


def test_lifecycle_and_order(writer):
    c = writer
    first = data(c.post(c.collection, json=MOCK | {"is_free_preview": True}), 201)
    assert first["series_id"] == c.sid and first["default_negative_marks"] == 0.25
    url = TESTS + "/" + str(first["id"])
    second = data(c.post(c.collection, json=MOCK | schedule() | dict(
        title="Grand Test", expected_question_count=80, display_order=1)), 201)
    counts(c, (2, 180))
    page = data(c.get(c.collection + "?page_size=1"))
    assert page["total"] == 2 and page["items"][0]["id"] == second["id"]
    assert data(c.get(c.collection + "?page_size=1&page=2"))["items"][0]["id"] == first["id"]
    assert data(c.get(c.collection + "?q=grand&test_type=scheduled&is_free_preview=false"))["total"] == 1
    assert data(c.get(c.collection + "?is_free_preview=true"))["total"] == 1
    assert data(c.get(url))["instructions"] == MOCK["instructions"]
    updated = data(c.patch(url, json=dict(expected_question_count=50, display_order=0,
                                          instructions=None, max_attempts=4)))
    assert updated["instructions"] is None and updated["max_attempts"] == 4
    assert updated["shuffle_options"] and updated["sectional_timer_enabled"]
    assert data(c.get(c.collection))["items"][0]["id"] == first["id"]
    counts(c, (2, 130))
    data(c.delete(url))
    assert c.delete(url).status_code == c.get(url).status_code == c.patch(url, json=MOCK).status_code == 404
    assert c.conn.scalar(select(Assessment.deleted_at).filter_by(id=first["id"])) is not None
    counts(c, (1, 80))
    assert data(c.get(c.collection))["total"] == 1


def test_schedule_and_merged_validation(writer):
    c = writer
    window = schedule()
    item = data(c.post(c.collection, json=MOCK | window), 201)
    url = TESTS + "/" + str(item["id"])
    stored = data(c.get(url))
    assert datetime.fromisoformat(stored["start_at"]) == datetime.fromisoformat(window["start_at"])
    assert datetime.fromisoformat(stored["start_at"]).utcoffset() == timedelta(0)
    for changes in [{}, {"test_type": "mock"}, {"start_at": None},
                    {"duration_minutes": 121, "expected_question_count": 99},
                    {"end_at": window["start_at"]}, {"negative_marking_enabled": False},
                    {"series_id": 42}, {"title": None}]:
        assert c.patch(url, json=changes).status_code == 422
    counts(c, (1, 100))
    updated = data(c.patch(url, json=dict(test_type="mock", start_at=None, end_at=None,
                                           result_visibility="immediate", answer_review_visibility="never",
                                           negative_marking_enabled=False, default_negative_marks=0)))
    assert updated["test_type"] == "mock" and updated["end_at"] is None
    assert data(c.patch(url, json=window))["test_type"] == "scheduled"


def test_invalid_configuration(writer):
    c = writer
    for change in [dict(title=" "), dict(test_type="unknown"), dict(duration_minutes=0),
                   dict(expected_question_count=-1), dict(max_attempts=0), dict(default_marks=0),
                   dict(default_marks=0.00001), dict(default_negative_marks=0),
                   dict(default_negative_marks=-1), dict(display_order=-1), dict(partner_id=1),
                   dict(test_type="scheduled"), dict(result_visibility="after_test_end"),
                   dict(answer_review_visibility="after_test_end"), dict(start_at=schedule()["start_at"]),
                   schedule() | dict(start_at="2030-04-01T12:00:00"),
                   schedule() | dict(start_at="2020-01-01T10:00:00Z", end_at="2020-01-01T11:00:00Z")]:
        assert c.post(c.collection, json=MOCK | change).status_code == 422, change
    counts(c, (0, 0))


def test_preview_rules(writer):
    c = writer
    item = data(c.post(c.collection, json=MOCK | {"is_free_preview": True}), 201)
    free = dict(access_type="free", price=0)
    assert c.patch(c.series, json=free).status_code == 409
    url = TESTS + "/" + str(item["id"])
    data(c.patch(url, json={"is_free_preview": False}))
    data(c.patch(c.series, json=free))
    assert c.patch(url, json={"is_free_preview": True}).status_code == 422
    assert c.post(c.collection, json=MOCK | {"is_free_preview": True}).status_code == 422
    counts(c, (1, 100))


def test_ownership_and_permissions(writer):
    c = writer
    url = TESTS + "/" + str(data(c.post(c.collection, json=MOCK), 201)["id"])
    second = c.account("other@example.com", "9988776655")
    assert c.get(c.collection).status_code == c.post(c.collection, json=MOCK).status_code == 404
    assert c.get(url).status_code == c.patch(url, json=MOCK).status_code == c.delete(url).status_code == 404
    for status in ["draft", "suspended"]:
        c.conn.execute(Partner.__table__.update().where(Partner.id == second).values(status=status))
        assert c.get(c.collection).status_code == c.post(c.collection, json=MOCK).status_code == 403
    c.headers.pop("Authorization")
    assert c.get(url).status_code == 401


def test_series_status_and_archive(writer):
    c = writer
    url = TESTS + "/" + str(data(c.post(c.collection, json=MOCK), 201)["id"])
    update = SeriesVersion.__table__.update().where(SeriesVersion.series_id == c.sid)
    for status in ["pending_review", "published", "suspended", "approved"]:
        c.conn.execute(update.values(status=status))
        data(c.get(url))
        assert c.post(c.collection, json=MOCK).status_code == 409
        assert c.patch(url, json=MOCK).status_code == c.delete(url).status_code == 409
    counts(c, (1, 100))
    c.conn.execute(update.values(status="rejected"))
    data(c.patch(url, json={"title": "Revision"}))
    data(c.delete(c.series))
    assert c.get(url).status_code == c.get(c.collection).status_code == 404
    assert c.patch(url, json=MOCK).status_code == c.delete(url).status_code == 404


def test_five_operations_and_postman(writer):
    operations = {(verb, path) for path, methods in app.openapi()["paths"].items()
                  for verb, operation in methods.items() if "Partner tests" in operation.get("tags", [])}
    assert len(operations) == 5
    path = Path(__file__).resolve().parents[1] / "individual-tests.postman_collection.json"
    requests = json.loads(path.read_text(encoding="utf-8"))["item"]
    test_id = None
    for item in requests:
        request = item["request"]
        route = request["url"].replace("{{base_url}}", "/api/v1").replace("{{series_id}}", "{series_id}")
        route = route.replace("{{test_id}}", "{test_id}")
        method = request["method"]
        operations.remove((method.lower(), route.split("?")[0]))
        url = "http://testserver" + route.format(series_id=writer.sid, test_id=test_id)
        kwargs = {"json": json.loads(request["body"]["raw"])} if "body" in request else {}
        result = data(writer.request(method, url, **kwargs), 201 if method == "POST" else 200)
        if method == "POST":
            test_id = result["id"]
        if "items" in result:
            assert result["items"][0]["id"] == test_id
    assert not operations
    counts(writer, (0, 0))
