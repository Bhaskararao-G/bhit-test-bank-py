import json
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select

from app.catalog import Exam, Language, Stage
from app.config import settings
from app.main import app
from app.partner import Partner, PartnerLanguage
from app.series import Series, SeriesVersion

URL = "http://testserver/api/v1/partner/test-series"


def data(response, status=200):
    assert response.status_code == status, response.text[:300]
    return response.json()["data"]


def image(color="blue"):
    buf = BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, "JPEG")
    return {"file": ("test.jpg", buf.getvalue(), "image/jpeg")}


@pytest.fixture
def writer(approved_partner):
    c = approved_partner
    c.payload = dict(title="IBPS PO 2027", exam_id=c.exam_id, stage_id=c.stage_id,
                     language_ids=c.language_ids, access_type="free", validity_days=90)
    return c


def test_draft_lifecycle(writer):
    c = writer
    series = data(c.post(URL, json=c.payload), 201)
    assert series["status"] == "draft" and series["partner_id"] == c.pid
    assert series["price"] == 0 and series["currency"] == "INR"
    url = URL + "/" + str(series["id"])
    assert data(c.get(url))["series_code"] == series["series_code"]
    assert c.get(url + "?thumbnail=true").status_code == 404
    changes = dict(access_type="paid", price=299.75, description="Prelims", language_ids=c.language_ids[:1])
    edited = data(c.patch(url, json=changes))
    assert all(edited[key] == value for key, value in changes.items())
    assert data(c.get(url))["language_ids"] == c.language_ids[:1]
    summary = data(c.get(url + "/summary"))
    assert summary["total_questions"] == summary["total_tests"] == 0
    assert summary["total_languages"] == 1 and summary["price"] == 299.75
    data(c.post(URL, json=c.payload | {"title": "Second"}), 201)
    page = data(c.get(URL, params=dict(status="draft", access_type="paid", q="ibps",
                                       stage_id=c.stage_id, exam_id=c.exam_id, language_id=c.language_ids[0])))
    assert page["total"] == 1 and page["items"][0]["id"] == series["id"]
    assert data(c.get(URL, params={"q": series["series_code"]}))["total"] == 1
    assert data(c.get(URL + "?page_size=1&page=2"))["items"][0]["id"] == series["id"]
    assert data(c.delete(url))["status"] == "archived"
    assert c.get(url).status_code == c.get(url + "/summary").status_code == 404
    assert c.delete(url).status_code == 404
    assert data(c.get(URL))["total"] == 1
    assert c.conn.scalar(select(Series.archived_at).filter_by(id=series["id"])) is not None


def test_series_validation(writer):
    c = writer
    other = c.key(Exam, "SBI_PO")
    stage = c.conn.scalar(select(Stage.id).filter_by(exam_id=other, live=True))
    for change in [dict(partner_id=c.pid), dict(status="published"), dict(total_tests=2),
                   dict(title=" "), dict(language_ids=[]), dict(language_ids=c.language_ids * 2),
                   dict(stage_id=stage), dict(exam_id=other, stage_id=stage), dict(validity_days=0),
                   dict(price=1), dict(access_type="paid"), dict(access_type="paid", price=-1),
                   dict(access_type="paid", price=1.234), dict(currency="USD")]:
        assert c.post(URL, json=c.payload | change).status_code == 422
    url = URL + "/" + str(data(c.post(URL, json=c.payload), 201)["id"])
    for change in [{}, {"access_type": "paid"}, {"title": None}, {"language_ids": [999999]}]:
        assert c.patch(url, json=change).status_code == 422
    c.conn.execute(PartnerLanguage.__table__.delete().where(
        PartnerLanguage.partner_id == c.pid, PartnerLanguage.language_id == c.language_ids[1]))
    assert c.post(URL, json=c.payload).status_code == 422
    data(c.patch(url, json={"language_ids": c.language_ids[:1]}))
    c.conn.execute(Language.__table__.update().where(Language.id == c.language_ids[0]).values(is_active=False))
    assert c.patch(url, json={"title": "Invalid"}).status_code == 422
    assert data(c.get(url))["title"] == c.payload["title"]


def test_series_thumbnail_and_ownership(writer, tmp_path, monkeypatch):
    c = writer
    url = URL + "/" + str(data(c.post(URL, json=c.payload), 201)["id"])
    upload = url + "/thumbnail"
    assert c.post(upload, files={"file": ("bad.pdf", b"%PDF-1 %%EOF", "application/pdf")}).status_code == 422
    assert c.post(upload, files={"file": ("big.png", b"x" * 5500000, "image/png")}).status_code == 413
    result = data(c.post(upload, files=image()), 201)
    assert "storage_key" not in result
    link = "http://testserver" + result["thumbnail_url"]
    old = c.get(link)
    assert old.headers["content-type"] == "image/png"
    data(c.post(upload, files=image("red")), 201)
    assert c.get(link).content != old.content
    assert len(list((tmp_path / "partners").iterdir())) == 1
    assert data(c.get(url + "/summary"))["has_thumbnail"]
    monkeypatch.setattr(settings, "partner_storage", "disabled")
    assert c.post(upload, files=image()).status_code == 503
    monkeypatch.setattr(settings, "partner_storage", "local")
    c.account("other@example.com", "9988776655")
    assert data(c.get(URL))["total"] == 0
    for path in [url, url + "/summary", link]:
        assert c.get(path).status_code == 404
    assert c.post(upload, files=image()).status_code == 404
    assert c.patch(url, json={"title": "Other"}).status_code == c.delete(url).status_code == 404


def test_series_locks(writer):
    c = writer
    item = data(c.post(URL, json=c.payload), 201)
    url = URL + "/" + str(item["id"])
    status = SeriesVersion.__table__.update().where(SeriesVersion.series_id == item["id"])
    for value in ["published", "pending_review", "approved", "suspended"]:
        c.conn.execute(status.values(status=value))
        assert c.patch(url, json={"title": "Changed"}).status_code == 409
        assert c.post(url + "/thumbnail", files=image()).status_code == 409
        assert c.delete(url).status_code == 409
    c.conn.execute(status.values(status="rejected"))
    data(c.patch(url, json={"title": "Corrected"}))
    for value in ["draft", "suspended"]:
        c.conn.execute(Partner.__table__.update().where(Partner.id == c.pid).values(status=value))
        assert c.get(URL).status_code == c.post(URL, json=c.payload).status_code == 403
    c.headers.pop("Authorization")
    assert c.get(URL).status_code == 401


def test_seven_series_operations_and_postman(writer):
    base = "/api/v1/partner/test-series"
    routes = {(verb, path) for path, verbs in app.openapi()["paths"].items()
              if path.startswith(base) for verb, operation in verbs.items()
              if "Partner test series" in operation["tags"]}
    assert len(routes) == 7
    assert not any("duplicate" in path for _, path in routes)
    path = Path(__file__).resolve().parents[1] / "test-series.postman_collection.json"
    requests = json.loads(path.read_text(encoding="utf-8"))["item"]
    variables = dict(exam_id=writer.exam_id, stage_id=writer.stage_id,
                     language_id=writer.language_ids[0], base_url="http://testserver/api/v1")

    def render(value):
        for key, item in variables.items():
            value = value.replace("{{" + key + "}}", str(item))
        return value

    for item in requests:
        request = item["request"]
        url = render(request["url"])
        body = request.get("body", {})
        kwargs = {}
        if "raw" in body:
            kwargs["json"] = json.loads(render(body["raw"]))
        elif "formdata" in body:
            kwargs["files"] = image()
        method = request["method"]
        result = data(writer.request(method, url, **kwargs), 201 if method == "POST" else 200)
        if url == URL and method == "POST":
            variables["series_id"] = result["id"]
        if url.endswith("/summary"):
            assert result["has_thumbnail"] and result["access_type"] == "free"
        route = request["url"].replace("{{base_url}}", "/api/v1").replace("{{series_id}}", "{series_id}")
        routes.remove((method.lower(), route.split("?")[0]))
    assert not routes
