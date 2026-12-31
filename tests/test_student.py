from datetime import timedelta

import pytest
from sqlalchemy import select

from app.database import utcnow
from app.student import Enrollment
from test_submission import ready, review, data

ROOT = "http://testserver/api/v1"
S = ROOT + "/student"


def login(c, mobile="9786543210"):
    creds = {"name": "Learner", "mobile": mobile, "password": "Demo@123", "confirm_password": "Demo@123"}
    data(c.post("register", json=creds), 201)
    token = data(c.post("login", json={"identifier": mobile, "password": creds["password"]}))["access_token"]
    return {"Authorization": "Bearer " + token}


def publish(c):
    data(c.post(c.series + "/submit"))
    data(c.patch(c.detail + "/approve", headers=c.admin))
    assert c.get(ROOT + f"/test-series/{c.sid}").status_code == 404
    data(c.patch(c.series + "/publish"))


@pytest.fixture
def student(review):
    c = review
    c.student = login(c)
    c.pub = ROOT + f"/test-series/{c.sid}"
    c.enroll = S + f"/test-series/{c.sid}/enroll"
    c.start = S + "/tests/" + c.test.split("/")[-1] + "/start"
    return c


def begin(c, changes=None):
    if changes:
        data(c.patch(c.test, json=changes))
    publish(c)
    data(c.post(c.enroll, headers=c.student), 201)
    a = data(c.post(c.start, headers=c.student))
    return S + "/attempts/" + str(a["id"])


def test_visibility_and_enrollment(student):
    c = student
    assert c.patch(c.series + "/publish").status_code == 409
    assert c.post(c.enroll, headers=c.student).status_code == 404
    assert c.post(c.start, headers=c.student).status_code == 404
    assert c.get(S + "/dashboard").status_code == 403
    publish(c)
    assert c.patch(c.series + "/publish").status_code == 409
    assert c.patch(c.series + "/unpublish", headers=c.student).status_code == 403
    public = data(c.get(c.pub))
    assert public["title"] == "Practice"
    assert data(c.get(ROOT + f"/partners/{c.pid}/test-series"))["items"][0] == public
    assert data(c.get(ROOT + "/test-series?q=Practice&exam_id=" + str(c.exam_id)))["total"] >= 1
    assert "questions" not in data(c.get(c.pub + "/tests"))[0]
    enrollment = data(c.post(c.enroll, headers=c.student), 201)
    assert c.post(c.enroll, headers=c.student).status_code == 409
    data(c.patch(c.series + "/unpublish"))
    assert c.get(c.pub).status_code == 404
    assert c.post(c.enroll, headers=login(c, "9786543220")).status_code == 404
    assert data(c.get(S + "/enrollments/" + str(enrollment["id"]), headers=c.student))["published"] is False
    data(c.post(c.start, headers=c.student))
    data(c.patch(c.series + "/publish"))
    assert data(c.get(S + "/dashboard", headers=c.student))["summary"]["enrolled"] == 1


def test_scoring_resume_and_privacy(student):
    c = student
    url = begin(c, dict(answer_review_visibility="after_submission", shuffle_options=True, shuffle_questions=True))
    assert data(c.post(c.start, headers=c.student))["number"] == 1
    other = login(c, "9786543221")
    assert c.get(url, headers=other).status_code == 404
    assert c.post(url + "/submit", headers=other).status_code == 404
    c.headers.update(c.student)
    paper = data(c.get(url + "/questions"))
    assert "correct_option" not in str(paper) and "explanation" not in str(paper)
    assert data(c.get(url + "/questions"))["questions"] == paper["questions"]
    assert c.get(url + "/solutions").status_code == c.get(url + "/result").status_code == 403
    path = url + f"/answers/{c.a}"
    assert c.put(path, json={"selected": "Z"}).status_code == 422
    data(c.put(path, json={"selected": "A"}))
    data(c.put(path, json={"selected": None}))
    assert data(c.get(url + "/summary"))["answered"] == 0
    data(c.patch(url + f"/questions/{c.b}/review", json={"flagged": True}))
    assert data(c.get(url + "/questions"))["flagged"] == 1
    data(c.put(path, json={"selected": "A"}))
    data(c.put(url + f"/answers/{c.b}", json={"selected": "B"}))
    result = data(c.post(url + "/submit"))["result"]
    assert float(result["score"]) == 1.75 and result["accuracy"] == 50
    assert data(c.post(url + "/submit"))["result"] == result
    assert c.post(c.start).status_code == c.put(path, json={"selected": "A"}).status_code == 409
    assert data(c.get(url + "/solutions"))["questions"][0]["correct_option"] == "A"
    assert data(c.get(url + "/section-analysis")) == result["sections"]
    assert data(c.get(S + "/performance"))["average_percent"] == 43.75
    assert data(c.get(S + "/performance/subjects"))[0]["correct"] == 1
    assert data(c.patch(S + "/profile", json={"name": "New", "preferred_language": "te"}))["name"] == "New"
    assert c.patch(S + "/profile", json={"name": "New", "preferred_language": "te", "role": "admin"}).status_code == 422


def test_schedule_and_expiration(student, monkeypatch):
    c = student
    now = utcnow()
    start = now + timedelta(hours=1)
    end = start + timedelta(hours=3)
    data(c.patch(c.test, json=dict(test_type="scheduled", start_at=start.isoformat()+"Z",
        end_at=end.isoformat()+"Z", result_visibility="after_test_end", answer_review_visibility="never")))
    publish(c)
    c.headers.update(c.student)
    data(c.post(c.enroll), 201)
    assert c.post(c.start).status_code == 409
    assert len(data(c.get(S + "/tests/upcoming"))) == 1
    monkeypatch.setattr("app.attempt_service.utcnow", lambda: start)
    url = S + "/attempts/" + str(data(c.post(c.start))["id"])
    monkeypatch.setattr("app.attempt_service.utcnow", lambda: start + timedelta(minutes=61))
    assert c.put(url + f"/answers/{c.a}", json={"selected": "A"}).status_code == 409
    assert c.get(url + "/result").status_code == 403
    assert "result" not in data(c.get(S + "/attempts"))[0]
    assert data(c.get(S + "/performance"))["released"] == 0
    monkeypatch.setattr("app.attempt_service.utcnow", lambda: end)
    assert data(c.get(url + "/result"))["result"]["unanswered"] == 2
    assert c.get(url + "/solutions").status_code == 403


def test_expired_enrollment(student):
    c = student
    publish(c)
    data(c.post(c.enroll, headers=c.student), 201)
    c.conn.execute(Enrollment.__table__.update().where(Enrollment.id == c.conn.scalar(
        select(Enrollment.id).order_by(Enrollment.id.desc()))).values(expires_at=utcnow()))
    assert c.post(c.start, headers=c.student).status_code == 409


def test_section_windows_and_reattempt(student, monkeypatch):
    c = student
    data(c.delete(c.link))
    data(c.patch(c.section, json=dict(expected_question_count=1, duration_minutes=25)))
    section = data(c.post(c.test + "/sections", json=dict(title="Second", subject_id=c.subject_id,
                   expected_question_count=1, duration_minutes=35, marks_per_question=3)), 201)
    data(c.post(ROOT + f"/partner/test-sections/{section['id']}/questions", json={"question_ids": [c.b]}), 201)
    now = utcnow()
    monkeypatch.setattr("app.attempt_service.utcnow", lambda: now)
    url = begin(c, dict(sectional_timer_enabled=True, max_attempts=2, result_visibility="never"))
    c.headers.update(c.student)
    assert [q["question_id"] for q in data(c.get(url + "/questions"))["questions"]] == [c.a]
    assert c.put(url + f"/answers/{c.b}", json={"selected": "A"}).status_code == 409
    data(c.put(url + f"/answers/{c.a}", json={"selected": "A"}))
    monkeypatch.setattr("app.attempt_service.utcnow", lambda: now + timedelta(minutes=25))
    second = data(c.get(url + "/questions"))
    assert second["answered"] == 1 and second["active_section_id"] == section["id"]
    assert second["questions"][0]["question_id"] == c.b
    assert float(second["questions"][0]["marks"]) == 3
    assert c.put(url + f"/answers/{c.a}", json={"selected": "B"}).status_code == 409
    monkeypatch.setattr("app.attempt_service.utcnow", lambda: now + timedelta(hours=1))
    assert data(c.get(S + "/attempts"))[0]["status"] == "submitted"
    assert c.get(url + "/section-analysis").status_code == 403
    assert data(c.get(S + "/performance/subjects")) == []
    second_try = data(c.post(c.start))
    assert second_try["number"] == 2
    assert data(c.get(S + f"/attempts/{second_try['id']}"))["answered"] == 0


def test_paid_series_does_not_grant_free_access(student):
    c = student
    data(c.patch(c.series, json={"access_type": "paid", "price": 499}))
    data(c.post(c.series + "/submit"))
    data(c.patch(c.detail + "/approve", headers=c.admin))
    assert c.patch(c.series + "/publish").status_code == 409
    assert c.post(c.enroll, headers=c.student).status_code == 404
