import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select

from app.catalog import Difficulty, Exam, Language, QuestionType, Tag, Topic
from app.partner import Partner
from app.question import QuestionVersion

ROOT = "http://testserver/api/v1/partner/"
QUESTIONS = ROOT + "questions"
IMAGES = ROOT + "question-images"


def data(response, status=200):
    assert response.status_code == status, response.text[:300]
    return response.json()["data"]


@pytest.fixture
def bank(approved_partner):
    client = approved_partner
    key = client.key
    exam, stage, subject = client.exam_id, client.stage_id, client.subject_id
    en, te = client.language_ids
    client.body = dict(
        exam_id=exam, stage_id=stage, subject_id=subject, topic_id=key(Topic, "PERCENTAGES"),
        difficulty_level_id=key(Difficulty, "EASY"), question_type_id=key(QuestionType, "SINGLE_MCQ"),
        translations=[dict(language_id=en, question_text="20% of 500?", explanation="Divide by five"),
                      dict(language_id=te, question_text="500 లో 20% ఎంత?")],
        options=[dict(key=k, translations=[dict(language_id=lang, text=t) for lang in [en, te]])
                 for k, t in zip("ABCD", ["50", "100", "150", "200"])],
        correct_option="B", tag_ids=[key(Tag, "IMPORTANT")])
    return client


def test_question_lifecycle(bank):
    c = bank
    created = data(c.post(QUESTIONS, json=c.body), 201)
    assert created["version"] == 1 and created["status"] == "active"
    url = QUESTIONS + "/" + str(created["id"])
    assert data(c.get(url))["correct_option"] == "B"
    assert c.post(QUESTIONS, json=c.body).status_code == 409
    params = dict(q="20%", language_id=c.body["translations"][1]["language_id"],
                  tag_id=c.body["tag_ids"][0], status="active", exam_id=c.body["exam_id"])
    page = data(c.get(QUESTIONS, params=params))
    assert page["total"] == 1 and "correct_option" not in page["items"][0]
    assert data(c.get(QUESTIONS, params={"q": created["question_code"]}))["total"] == 1
    assert data(c.get(QUESTIONS, params={"q": "99%"}))["total"] == 0
    assert data(c.get(QUESTIONS, params={"page": 2, "page_size": 1}))["items"] == []
    assert c.patch(url, json={"correct_option": "Z"}).status_code == 422
    assert c.patch(url, json={}).status_code == 422
    edited = data(c.patch(url + "?expected_version=1", json={"correct_option": "A", "tag_ids": []}))
    assert edited["version"] == 2 and edited["correct_option"] == "A"
    assert c.patch(url + "?expected_version=1", json={"correct_option": "B"}).status_code == 409
    assert data(c.get(QUESTIONS, params=params))["total"] == 0
    assert data(c.patch(url + "/deactivate"))["status"] == "inactive"
    assert data(c.get(QUESTIONS + "?status=inactive"))["total"] == 1
    assert data(c.patch(url + "/activate"))["status"] == "active"
    data(c.delete(url))
    assert c.get(url).status_code == c.patch(url + "/activate").status_code == 404
    assert data(c.get(QUESTIONS))["total"] == 0
    versions = c.conn.scalars(select(QuestionVersion.content).filter_by(
        question_id=created["id"]).order_by(QuestionVersion.version))
    assert [v["correct_option"] for v in versions] == ["B", "A"]
    data(c.post(QUESTIONS, json=c.body), 201)


def test_invalid_question(bank):
    c = bank
    options = c.body["options"]
    for change in [
        dict(partner_id=c.pid), dict(topic_id=c.key(Topic, "GRAMMAR")),
        dict(stage_id=999999), dict(exam_id=c.key(Exam, "SBI_PO")), dict(tag_ids=[999999]),
        dict(correct_option="Z"), dict(options=[options[0], options[0]]),
        dict(options=[options[0], options[1] | {"translations": options[1]["translations"][:1]}]),
        dict(translations=c.body["translations"][:1] * 2), dict(options=[]),
    ]:
        assert c.post(QUESTIONS, json=c.body | change).status_code == 422
    url = QUESTIONS + "/" + str(data(c.post(QUESTIONS, json=c.body), 201)["id"])
    data(c.patch(url + "/deactivate"))
    c.conn.execute(Topic.__table__.update().where(Topic.id == c.body["topic_id"]).values(is_active=False))
    assert c.patch(url + "/activate").status_code == 422
    assert c.post(QUESTIONS, json=c.body).status_code == 422


def test_private_images_and_ownership(bank):
    c = bank
    assert c.post(IMAGES, files={"file": ("x.pdf", b"%PDF-1.4 %%EOF", "application/pdf")}).status_code == 422
    assert c.post(IMAGES, files={"file": ("x.png", b"invalid", "image/png")}).status_code == 422
    buf = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(buf, format="JPEG")
    image = data(c.post(IMAGES, files={"file": ("x.jpg", buf.getvalue(), "image/jpeg")}), 201)
    assert "storage_key" not in image
    item = c.body["translations"][0]
    item.pop("question_text")
    item["image_id"] = image["image_id"]
    url = QUESTIONS + "/" + str(data(c.post(QUESTIONS, json=c.body), 201)["id"])
    img = url + "?image_id=" + str(image["image_id"])
    assert c.get(img).content.startswith(b"\x89PNG")
    assert c.get(url + "?image_id=999999").status_code == 404
    second = c.account("second@example.com", "9988776655")
    assert data(c.get(QUESTIONS))["total"] == 0
    assert c.get(url).status_code == c.get(img).status_code == 404
    assert c.patch(url, json={"correct_option": "A"}).status_code == 404
    assert c.patch(url + "/deactivate").status_code == c.delete(url).status_code == 404
    assert c.post(QUESTIONS, json=c.body).status_code == 422
    c.conn.execute(Partner.__table__.update().where(Partner.id == second).values(status="suspended"))
    assert c.get(QUESTIONS).status_code == c.post(QUESTIONS, json=c.body).status_code == 403


def test_postman_workflow(bank):
    path = Path(__file__).resolve().parents[1] / "questions.postman_collection.json"
    collection = json.loads(path.read_text(encoding="utf-8"))
    variables = {k: v for k, v in bank.body.items() if k.endswith("_id")}
    variables.update(base_url="http://testserver/api/v1", language_id=bank.key(Language, "en"))

    def render(value):
        for key, item in variables.items():
            value = value.replace("{{" + key + "}}", str(item))
        return value

    for item in collection["item"]:
        request = item["request"]
        body = request.get("body", {})
        kwargs = {}
        if "raw" in body:
            kwargs["json"] = json.loads(render(body["raw"]))
        elif "formdata" in body:
            png = BytesIO()
            Image.new("RGB", (4, 4)).save(png, "PNG")
            kwargs["files"] = {"file": ("test.png", png.getvalue(), "image/png")}
        url = render(request["url"])
        result = data(bank.request(request["method"], url, **kwargs),
                      201 if request["method"] == "POST" else 200)
        if url == QUESTIONS:
            variables["question_id"] = result["id"]
        if "items" in result:
            assert result["total"] == 1
