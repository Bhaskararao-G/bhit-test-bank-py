import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app.catalog import Difficulty, QuestionType, Topic
from app.main import app
from app.partner import Partner
from app.series import SeriesVersion

ROOT = "http://testserver/api/v1/partner"
BANK = ROOT + "/questions"
SINGLE = ROOT + "/test-questions/"


def data(res, status=200):
    assert res.status_code == status, res.text[:400]
    return res.json()["data"]


@pytest.fixture
def author(approved_partner):
    c = approved_partner
    c.easy = c.key(Difficulty, "EASY")
    c.hard = c.key(Difficulty, "HARD")
    c.topic = c.key(Topic, "PERCENTAGES")
    series = data(c.post(ROOT + "/test-series", json=dict(
        title="Practice", exam_id=c.exam_id, stage_id=c.stage_id,
        language_ids=c.language_ids, access_type="free", validity_days=30)), 201)
    c.sid = series["id"]
    c.series = ROOT + "/test-series/" + str(c.sid)
    c.test_body = dict(title="Practice test", test_type="mock", duration_minutes=60,
                       expected_question_count=10, default_marks=2, negative_marking_enabled=True,
                       default_negative_marks=0.25)
    test = data(c.post(c.series + "/tests", json=c.test_body), 201)
    c.test = ROOT + "/tests/" + str(test["id"])
    c.section_body = dict(title="Quant", subject_id=c.subject_id, expected_question_count=3)
    c.section = ROOT + "/test-sections/" + str(data(
        c.post(c.test + "/sections", json=c.section_body), 201)["id"])
    c.url = c.section + "/questions"
    c.auto = c.section + "/auto-select"

    def create(text, difficulty=None, languages=None, image_id=None):
        ids = languages or c.language_ids
        payload = dict(exam_id=c.exam_id, stage_id=c.stage_id, subject_id=c.subject_id,
                       topic_id=c.topic, difficulty_level_id=difficulty or c.easy,
                       question_type_id=c.key(QuestionType, "SINGLE_MCQ"),
                       translations=[dict(language_id=i, question_text=text, image_id=image_id) for i in ids],
                       options=[dict(key=k, translations=[dict(language_id=i, text=k) for i in ids])
                                for k in ["A", "B"]], correct_option="A")
        return data(c.post(BANK, json=payload), 201)["id"]

    c.create = create
    c.a, c.b = create("First"), create("Second")
    c.proposal = dict(topic_ids=[c.topic], difficulty_distribution=[dict(difficulty_level_id=c.easy, count=2)])
    return c


def test_lifecycle(author):
    c = author
    result = data(c.post(c.url, json={"question_ids": [c.b, c.a]}), 201)
    assert result["total_marks"] == 4 and result["remaining_questions"] == 1
    b, a = result["items"]
    assert b["question_id"] == c.b and a["question_id"] == c.a
    url = SINGLE + str(a["id"])
    assert c.patch(url, json={}).status_code == 422
    assert c.patch(url, json=dict(marks=0)).status_code == 422
    edited = data(c.patch(url, json=dict(marks=3.5, negative_marks=0)))
    assert edited["total_marks"] == 5.5 and edited["items"][1]["negative_marks"] == 0
    summary = data(c.get(c.test + "/sections"))
    assert summary["total_marks"] == 7.5 and summary["assigned_marks"] == 5.5
    data(c.patch(c.section, json=dict(marks_per_question=4)))
    reset = data(c.patch(url, json=dict(marks=None, negative_marks=None)))
    assert reset["total_marks"] == 8 and reset["items"][1]["negative_marks"] == 0.25
    for invalid in [[a["id"]], [a["id"], a["id"]], [b["id"], 999999]]:
        assert c.patch(c.url + "/reorder", json=dict(test_question_ids=invalid)).status_code == 422
    ordered = data(c.patch(c.url + "/reorder", json=dict(test_question_ids=[a["id"], b["id"]])))
    assert [item["question_id"] for item in ordered["items"]] == [c.a, c.b]
    result = data(c.delete(url))
    assert result["items"][0]["display_order"] == 1 and result["total"] == 1
    assert c.delete(url).status_code == 404
    assert data(c.get(BANK + "/" + str(c.a)))["status"] == "active"


def test_auto_proposal_and_versions(author):
    c = author
    assert c.post(c.auto, json=c.proposal | {"topic_ids": [999999]}).status_code == 422
    assert c.post(c.auto, json={"difficulty_distribution": [{"difficulty_level_id": 999999, "count": 1}]}).status_code == 422
    c.create("Hard", c.hard)
    proposal = data(c.post(c.auto, json=c.proposal))
    assert set(proposal["selection"]["question_ids"]) == {c.a, c.b}
    assert data(c.get(c.url))["total"] == 0
    bank_url = BANK + "/" + str(c.a)
    data(c.patch(bank_url, json=dict(correct_option="B")))
    assert c.post(c.url, json=proposal["selection"]).status_code == 409
    assert data(c.get(c.url))["total"] == 0
    c.proposal["difficulty_distribution"].append(dict(difficulty_level_id=c.hard, count=1))
    proposal = data(c.post(c.auto, json=c.proposal))
    data(c.post(c.url, json=proposal["selection"]), 201)
    data(c.patch(bank_url, json=dict(correct_option="A")))
    data(c.delete(bank_url))
    saved = next(q for q in data(c.get(c.url))["items"] if q["question_id"] == c.a)
    assert saved["version"] == 2 and saved["question"]["correct_option"] == "B"
    assert c.post(c.auto, json=c.proposal).status_code == 422


def test_scope_capacity_and_language(author):
    c = author
    mono = c.create("English only", languages=c.language_ids[:1])
    data(c.patch(BANK + f"/{c.b}/deactivate"))
    for ids in [[c.a, c.a], [c.a, mono], [c.a, c.b], [999999], [1, 2, 3, 4]]:
        assert c.post(c.url, json={"question_ids": ids}).status_code == 422
    assert data(c.get(c.url))["total"] == 0
    shortage = data(c.post(c.auto, json=c.proposal))
    assert not shortage["can_apply"] and shortage["shortages"][0]["missing"] == 1
    assert shortage["selection"] is None
    data(c.patch(c.series, json={"language_ids": c.language_ids[:1]}))
    data(c.post(c.url, json={"question_ids": [mono, c.a]}), 201)
    assert c.patch(c.series, json={"language_ids": c.language_ids}).status_code == 409
    assert c.patch(c.section, json={"expected_question_count": 1}).status_code == 409
    assert c.patch(c.section, json={"subject_id": 999999}).status_code == 409
    sid = data(c.post(c.test + "/sections", json=c.section_body), 201)["id"]
    other = ROOT + f"/test-sections/{sid}"
    assert c.post(other + "/questions", json={"question_ids": [c.a]}).status_code == 409
    assert data(c.post(other + "/auto-select", json=c.proposal))["shortages"][0]["available"] == 0
    data(c.delete(c.section))
    data(c.post(other + "/questions", json={"question_ids": [c.a]}), 201)


def test_permissions_and_negative_marking(author):
    c = author
    item = data(c.post(c.url, json={"question_ids": [c.a]}), 201)["items"][0]
    url = SINGLE + str(item["id"])
    data(c.patch(url, json=dict(negative_marks=0.5)))
    change = dict(negative_marking_enabled=False, default_negative_marks=0)
    assert c.patch(c.test, json=change).status_code == 409
    data(c.patch(url, json=dict(negative_marks=None)))
    data(c.patch(c.test, json=change))
    assert c.patch(url, json=dict(negative_marks=1)).status_code == 422
    c.conn.execute(SeriesVersion.__table__.update().where(
        SeriesVersion.series_id == c.sid).values(status="published"))
    data(c.get(c.url))
    assert c.post(c.auto, json=c.proposal).status_code == c.delete(url).status_code == 409
    assert c.post(c.url, json={"question_ids": [c.b]}).status_code == 409
    second = c.account("second@example.com", "9988776655")
    assert c.get(c.url).status_code == c.post(c.auto, json=c.proposal).status_code == 404
    assert c.patch(url, json=dict(marks=2)).status_code == c.delete(url).status_code == 404
    c.conn.execute(Partner.__table__.update().where(Partner.id == second).values(status="suspended"))
    assert c.get(c.url).status_code == 403
    c.headers.pop("Authorization")
    assert c.get(c.url).status_code == 401


def test_pinned_image(author):
    c = author
    buf = BytesIO()
    Image.new("RGB", (5, 5)).save(buf, "PNG")
    image = data(c.post(ROOT + "/question-images", files={"file": ("q.png", buf.getvalue(), "image/png")}), 201)
    qid = c.create("Diagram", image_id=image["image_id"])
    data(c.post(c.url, json={"question_ids": [qid]}), 201)
    data(c.delete(BANK + f"/{qid}"))
    assert c.get(c.url, params={"image_id": image["image_id"]}).headers["content-type"] == "image/png"
    assert c.get(c.url + "?image_id=999999").status_code == 404


def test_postman_assignment_workflow(author):
    operations = {(verb, path) for path, methods in app.openapi()["paths"].items()
                  for verb, op in methods.items() if "Partner test questions" in op.get("tags", [])}
    assert len(operations) == 6
    path = Path(__file__).resolve().parents[1] / "test-questions.postman_collection.json"
    variables = dict(base_url="http://testserver/api/v1", section_id=author.section.split("/")[-1],
                     difficulty_level_id=author.easy)

    def render(text):
        for key, value in variables.items():
            text = text.replace("{{" + key + "}}", str(value))
        return text

    for item in json.loads(path.read_text(encoding="utf-8"))["item"]:
        request = item["request"]
        route = request["url"].replace("{{base_url}}", "/api/v1").replace("first_assignment_id", "assignment_id")
        method = request["method"]
        operations.remove((method.lower(), route.replace("{{", "{").replace("}}", "}")))
        body = json.loads(render(request.get("body", {}).get("raw", "null")))
        url = render(request["url"])
        adding = method == "POST" and url == author.url
        result = data(author.request(method, url, json=body), 201 if adding else 200)
        if url == author.auto:
            variables["selection"] = json.dumps(result["selection"])
        if adding:
            ids = [q["id"] for q in result["items"]]
            variables["first_assignment_id"] = ids[0]
            variables["order"] = json.dumps({"test_question_ids": ids[::-1]})
    assert not operations
    assert data(author.get(author.url))["total"] == 1
