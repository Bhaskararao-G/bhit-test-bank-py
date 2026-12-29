import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.catalog import ExamSubject, Stage, Subject
from app.main import app
from app.partner import Partner, PartnerSubject
from app.section import Section
from app.series import SeriesVersion

ROOT = "http://testserver/api/v1/partner"
SINGLE = ROOT + "/test-sections/"
TEST = dict(title="Mock", test_type="mock", expected_question_count=100, duration_minutes=60,
            sectional_timer_enabled=True, default_marks=2, negative_marking_enabled=True,
            default_negative_marks=0.25)


def data(res, status=200):
    assert res.status_code == status, res.text[:300]
    return res.json()["data"]


@pytest.fixture
def writer(approved_partner):
    c = approved_partner
    series = data(c.post(ROOT + "/test-series", json=dict(
        title="Banking", exam_id=c.exam_id, stage_id=c.stage_id, language_ids=c.language_ids,
        access_type="free", validity_days=90)), 201)
    c.sid = series["id"]
    c.series = ROOT + "/test-series/" + str(c.sid)
    c.tid = data(c.post(c.series + "/tests", json=TEST), 201)["id"]
    c.test_url = ROOT + "/tests/" + str(c.tid)
    c.sections = c.test_url + "/sections"
    c.body = dict(title="Quant", subject_id=c.subject_id, duration_minutes=20, expected_question_count=30)
    return c


def add(c, **changes):
    return data(c.post(c.sections, json=c.body | changes), 201)


def test_order_totals_and_inheritance(writer):
    c = writer
    a = add(c)
    b = add(c, title="Part B", marks_per_question=1, negative_marks=0, display_order=1)
    assert a["marks_per_question"] == 2 and a["inherits_marks"] and a["negative_marks"] == 0.25
    assert b["negative_marks"] == 0 and not b["inherits_negative_marks"]
    result = data(c.get(c.sections))
    assert result["total_marks"] == 90 and result["remaining_questions"] == 40
    assert result["remaining_minutes"] == 20
    assert [s["id"] for s in result["items"]] == [b["id"], a["id"]]
    data(c.patch(c.test_url, json={"default_marks": 3}))
    assert data(c.get(c.sections))["total_marks"] == 120
    url = SINGLE + str(b["id"])
    edited = data(c.patch(url, json=dict(marks_per_question=None, negative_marks=None, display_order=2)))
    assert edited["marks_per_question"] == 3 and edited["negative_marks"] == 0.25
    last = add(c, title="Part C", expected_question_count=40)
    ids = [last["id"], a["id"], b["id"]]
    ordered = data(c.patch(c.sections + "/reorder", json={"section_ids": ids}))
    assert ordered["remaining_questions"] == ordered["remaining_minutes"] == 0
    assert [s["id"] for s in ordered["items"]] == ids
    assert [s["display_order"] for s in ordered["items"]] == [1, 2, 3]
    data(c.delete(SINGLE + str(a["id"])))
    assert c.delete(SINGLE + str(a["id"])).status_code == 404
    assert c.conn.scalar(select(Section.deleted_at).filter_by(id=a["id"])) is not None
    remaining = data(c.get(c.sections))
    assert [s["display_order"] for s in remaining["items"]] == [1, 2]
    assert remaining["remaining_questions"] == 30 and remaining["remaining_minutes"] == 20
    assert data(c.get(c.series + "/summary"))["total_questions"] == 100


def test_reorder_is_atomic_and_scoped(writer):
    c = writer
    a, b = add(c)["id"], add(c, title="B")["id"]
    other = data(c.post(c.series + "/tests", json=TEST), 201)["id"]
    foreign = data(c.post(ROOT + f"/tests/{other}/sections", json=c.body), 201)["id"]
    for invalid in [[], [a], [b, b], [foreign, a], [a, b, foreign]]:
        assert c.patch(c.sections + "/reorder", json={"section_ids": invalid}).status_code == 422
    assert [s["id"] for s in data(c.get(c.sections))["items"]] == [a, b]


def test_validation_and_parent_edits(writer):
    c = writer
    for change in [dict(title=" "), dict(subject_id=c.key(Subject, "ENGLISH")),
                   dict(expected_question_count=0), dict(duration_minutes=None), dict(duration_minutes=0),
                   dict(display_order=3), dict(marks_per_question=0), dict(negative_marks=-1),
                   dict(test_id=c.tid), dict(marks_per_question=1.23456)]:
        assert c.post(c.sections, json=c.body | change).status_code == 422
    a = add(c, negative_marks=0.5)
    url = SINGLE + str(a["id"])
    for change in [{}, {"title": None}, {"subject_id": 999999}, {"expected_question_count": 110},
                   {"duration_minutes": 61}, {"duration_minutes": None}, {"test_id": c.tid}]:
        assert c.patch(url, json=change).status_code == 422
    for change in [dict(expected_question_count=71), dict(duration_minutes=41)]:
        assert c.post(c.sections, json=c.body | change).status_code == 422
    for change in [dict(duration_minutes=19), dict(expected_question_count=29),
                   dict(negative_marking_enabled=False, default_negative_marks=0)]:
        assert c.patch(c.test_url, json=change).status_code == 422
    assert data(c.get(c.sections))["items"] == [a]
    stage = c.conn.execute(Stage.__table__.insert().values(
        exam_id=c.exam_id, code="UNMAPPED_SECTIONS", name_en="Unmapped")).inserted_primary_key[0]
    assert c.patch(c.series, json={"stage_id": stage}).status_code == 422
    c.conn.execute(ExamSubject.__table__.update().where(
        ExamSubject.stage_id == c.stage_id, ExamSubject.subject_id == c.subject_id).values(is_active=False))
    assert c.post(c.sections, json=c.body).status_code == 422
    assert c.patch(url, json={"title": "Changed"}).status_code == 422
    data(c.delete(url))


def test_untimed_and_unmapped(writer):
    c = writer
    data(c.patch(c.test_url, json=dict(sectional_timer_enabled=False,
                                       negative_marking_enabled=False, default_negative_marks=0)))
    assert c.post(c.sections, json=c.body | {"negative_marks": 1}).status_code == 422
    a = add(c, duration_minutes=None)
    assert a["negative_marks"] == 0
    assert data(c.get(c.sections))["remaining_minutes"] is None
    assert c.patch(c.test_url, json={"sectional_timer_enabled": True}).status_code == 422
    data(c.patch(SINGLE + str(a["id"]), json={"duration_minutes": 10}))
    data(c.patch(c.test_url, json={"sectional_timer_enabled": True}))
    c.conn.execute(PartnerSubject.__table__.delete().where(PartnerSubject.partner_id == c.pid))
    assert c.post(c.sections, json=c.body).status_code == 422


def test_partner_access_and_archives(writer):
    c = writer
    a = add(c)
    url = SINGLE + str(a["id"])
    order = {"section_ids": [a["id"]]}
    original = c.headers["Authorization"]
    other = c.account("other@example.com", "9988776655")
    assert c.get(c.sections).status_code == c.post(c.sections, json=c.body).status_code == 404
    assert c.patch(url, json=c.body).status_code == c.delete(url).status_code == 404
    assert c.patch(c.sections + "/reorder", json=order).status_code == 404
    c.conn.execute(Partner.__table__.update().where(Partner.id == other).values(status="suspended"))
    assert c.get(c.sections).status_code == 403
    c.headers.pop("Authorization")
    assert c.get(c.sections).status_code == 401
    c.headers["Authorization"] = original
    update = SeriesVersion.__table__.update().where(SeriesVersion.series_id == c.sid)
    c.conn.execute(update.values(status="published"))
    data(c.get(c.sections))
    assert c.patch(url, json=c.body).status_code == c.delete(url).status_code == 409
    assert c.patch(c.sections + "/reorder", json=order).status_code == 409
    assert c.post(c.sections, json=c.body).status_code == 409
    c.conn.execute(update.values(status="rejected"))
    data(c.patch(url, json={"title": "Corrected"}))
    data(c.delete(c.test_url))
    assert c.get(c.sections).status_code == c.delete(url).status_code == 404
    other_test = data(c.post(c.series + "/tests", json=TEST), 201)["id"]
    data(c.delete(c.series))
    assert c.get(ROOT + f"/tests/{other_test}/sections").status_code == 404


def test_section_postman_collection(writer):
    operations = {(method, path) for path, methods in app.openapi()["paths"].items()
                  for method, op in methods.items() if "Partner test sections" in op.get("tags", [])}
    assert len(operations) == 5
    path = Path(__file__).resolve().parents[1] / "test-sections.postman_collection.json"
    variables = {"test_id": writer.tid, "subject_id": writer.subject_id}
    for item in json.loads(path.read_text(encoding="utf-8"))["item"]:
        request = item["request"]
        route = request["url"].replace("{{base_url}}", "/api/v1").replace("{{", "{").replace("}}", "}")
        method = request["method"]
        operations.remove((method.lower(), route))
        body = request.get("body", {}).get("raw", "null")
        for key, value in variables.items():
            body = body.replace("{{" + key + "}}", str(value))
        response = writer.request(method, "http://testserver" + route.format(**variables), json=json.loads(body))
        result = data(response, 201 if method == "POST" else 200)
        if method == "POST":
            variables["section_id"] = result["id"]
    assert not operations
    assert data(writer.get(writer.sections))["total"] == 0
