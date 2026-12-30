from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalog import Category, Exam, Language, Subject
from app import storage_service
from app.config import Settings, settings
from app.database import User
from app.manage import create_admin
from app.partner import Partner
from app.schemas import Register
from app.seed import seed

API = "http://testserver/api/v1/"
P = API + "partner/"
A = API + "admin/"
PW = "Demo@123"
SIGNUP = dict(name="Demo Partner", mobile="9876543210", email="partner@example.com",
              password=PW, confirm_password=PW, partner_type="individual", business_name="Demo Academy")
PROFILE = dict(display_name="Demo", description="Exam prep", city="Hyderabad", state="Telangana",
               address_line1="Demo street", pincode="500081", experience_years=0)
LOGIN = dict(identifier=SIGNUP["email"], password=PW)


def test_private_s3_files(monkeypatch):
    monkeypatch.setattr(settings, "partner_storage", "s3")
    monkeypatch.setattr(settings, "partner_s3_bucket", "private-test")
    client = Mock()
    monkeypatch.setattr(storage_service, "client", lambda: client)
    data = b"%PDF-1.4\n%%EOF"
    key = storage_service.store(data, "application/pdf")
    assert key.startswith("partners/")
    client.put_object.assert_called_once_with(
        Bucket="private-test", Key=key, Body=data, ContentType="application/pdf")
    client.get_object.return_value = {"Body": BytesIO(data)}
    doc = SimpleNamespace(storage_key=key, document_type="identity_proof",
                          content_type="application/pdf")
    result = storage_service.download(doc)
    assert result.body == data
    assert result.headers["Content-Disposition"].startswith("attachment")
    client.get_object.assert_called_once_with(Bucket="private-test", Key=key)
    storage_service.discard(key)
    client.delete_object.assert_called_once_with(Bucket="private-test", Key=key)


def response(res, status=200):
    assert res.status_code == status, res.text[:300]
    return res.json()["data"]


def headers(session):
    return {"Authorization": "Bearer " + session["access_token"]}


@pytest.fixture
def partner(client, tmp_path, monkeypatch):
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(settings, "partner_storage", "local")
    monkeypatch.setattr(settings, "partner_file_dir", str(tmp_path))
    monkeypatch.setattr(settings, "partner_required_documents", {
        "individual": ["identity_proof"], "institute": ["identity_proof", "business_registration"]})
    signup = {key: value for key, value in SIGNUP.items() if key != "business_name"}
    data = response(client.post(P + "auth/register", json=signup), 201)
    assert data["status"] == "draft" and data["role"] == "partner"
    client.partner_id = data["partner_id"]
    client.session = response(client.post(P + "auth/login", json=LOGIN))
    client.headers.update(headers(client.session))
    return client


def test_partner_sessions(partner):
    c = partner
    assert c.session["partner"]["next_step"] == "select_expertise"
    assert response(c.get("me"))["role"] == "partner"
    # This fixture explicitly requires identity proof.
    assert response(c.get(P + "onboarding-status"))["completion_percentage"] == 50
    assert c.post("login", json=LOGIN).status_code == 401
    assert c.post(A + "auth/login", json=LOGIN).status_code == 401
    assert c.get(A + "partners").status_code == 403
    assert c.post(P + "auth/register", json=SIGNUP).status_code == 409
    assert c.conn.scalar(select(Partner.id).where(Partner.id == c.partner_id)) == c.partner_id
    assert c.patch(P + "profile", json={"status": "approved"}).status_code == 422
    assert c.post(P + "submit-for-approval").status_code == 422
    original = {"refresh_token": c.session["refresh_token"]}
    rotated = response(c.post("refresh", json=original))
    assert rotated["partner"]["id"] == c.partner_id
    assert c.post("refresh", json=original).status_code == 401
    response(c.post("logout", json={"refresh_token": rotated["refresh_token"]}))
    assert c.post("refresh", json={"refresh_token": rotated["refresh_token"]}).status_code == 401


def test_signup_and_student_boundary(client):
    bad = SIGNUP | {"role": "admin"}
    for change in [bad, {"email": None}, {"partner_type": "admin"}, {"business_name": "x" * 161}]:
        assert client.post(P + "auth/register", json=SIGNUP | change).status_code == 422
    student = {k: v for k, v in SIGNUP.items() if k not in ("business_name", "partner_type")}
    response(client.post("register", json=student), 201)
    assert client.post(P + "auth/register", json=SIGNUP).status_code == 409
    student_session = response(client.post("login", json=LOGIN))
    assert client.get(P + "profile", headers=headers(student_session)).status_code == 403
    assert client.get(P + "dashboard").status_code == 401
    assert client.post(P + "auth/login", json=LOGIN).status_code == 401


@pytest.mark.parametrize("fields", [{}, {"business_name": None}, {"business_name": "  "}])
def test_individual_optional_name(client, fields):
    data = {k: v for k, v in SIGNUP.items() if k != "business_name"} | fields
    registered = response(client.post(P + "auth/register", json=data), 201)
    assert registered["business_name"] is None and registered["profile_completed"]
    session = response(client.post(P + "auth/login", json=LOGIN))
    assert session["partner"]["completion_percentage"] == 75
    assert session["partner"]["next_step"] == "select_expertise"
    auth = headers(session)
    assert client.post(P + "submit-for-approval", headers=auth).status_code == 422
    for value, expected in [(" Demo ", "Demo"), (" ", None)]:
        result = client.patch(P + "profile", headers=auth, json={"business_name": value})
        assert response(result)["business_name"] == expected


@pytest.mark.parametrize("kind", ["publisher", "institute", "organization"])
def test_business_name_required(client, kind):
    data = SIGNUP | {"partner_type": kind}
    missing = {k: v for k, v in data.items() if k != "business_name"}
    assert client.post(P + "auth/register", json=missing).status_code == 422
    for value in [None, " "]:
        assert client.post(P + "auth/register", json=data | {"business_name": value}).status_code == 422
    assert not response(client.post(P + "auth/register", json=data), 201)["profile_completed"]
    auth = headers(response(client.post(P + "auth/login", json=LOGIN)))
    state = response(client.get(P + "onboarding-status", headers=auth))
    assert not state["profile_completed"] and state["next_step"] == "complete_profile"
    assert {"display_name", "description", "address_line1", "city", "state", "pincode"} <= set(state["missing_fields"])
    response(client.patch(P + "profile", headers=auth, json=PROFILE))
    assert response(client.get(P + "onboarding-status", headers=auth))["profile_completed"]
    assert client.patch(P + "profile", headers=auth, json={"business_name": None}).status_code == 422


@pytest.mark.parametrize("value", ["1234567", "123456789"])
def test_partner_password_length(client, value):
    data = SIGNUP | dict(password=value, confirm_password=value)
    assert client.post(P + "auth/register", json=data).status_code == 422


def image():
    buf = BytesIO()
    Image.new("RGB", (5, 5), "blue").save(buf, "PNG")
    return "demo.png", buf.getvalue(), "image/png"


def upload(c):
    doc = response(c.post(P + "documents", files={"file": image()},
                          data={"document_type": "identity_proof"}), 201)
    assert "storage_key" not in doc
    return doc["id"]


def test_file_privacy(partner, monkeypatch):
    c = partner
    endpoint = P + "documents"
    assert c.post(endpoint, files={"file": ("a.png", b"bad", "image/png")},
                  data={"document_type": "identity_proof"}).status_code == 422
    assert c.post(endpoint, files={"file": image()}, data={"document_type": "logo"}).status_code == 422
    doc = upload(c)
    assert c.post(endpoint, files={"file": image()}, data={"document_type": "identity_proof"}).status_code == 409
    url = endpoint + f"/{doc}"
    assert c.get(url + "/download").content == image()[1]
    other = SIGNUP | {"email": "second@example.com", "mobile": "9876543211", "partner_type": "institute"}
    response(c.post(P + "auth/register", json=other), 201)
    auth = headers(response(c.post(P + "auth/login", json=LOGIN | {"identifier": other["mobile"]})))
    assert "business_registration" in response(c.get(P + "approval-status", headers=auth))["missing_fields"]
    assert c.get(url, headers=auth).status_code == 404
    assert c.get(url + "/download", headers=auth).status_code == 404
    assert c.delete(url, headers=auth).status_code == 404
    assert c.get(A + f"partner-documents/{doc}/download").status_code == 403
    response(c.delete(url))
    assert c.get(url).status_code == 404
    monkeypatch.setenv("RENDER", "true")
    assert c.post(endpoint, files={"file": image()}, data={"document_type": "identity_proof"}).status_code == 503


@pytest.fixture
def selected_expertise(partner):
    c = partner
    with Session(c.conn, join_transaction_mode="create_savepoint") as db:
        seed(db)
        create_admin(db, Register(name="Admin", mobile="9988776655", email="admin@example.com",
                                  password=PW, confirm_password=PW))
        db.commit()

    def key(model, code):
        return c.conn.scalar(select(model.id).filter_by(code=code, live=True))

    c.admin = headers(response(c.post(A + "auth/login", json=LOGIN | {"identifier": "admin@example.com"})))
    c.admin_url = A + f"partners/{c.partner_id}"
    c.public_url = API + f"partners/{c.partner_id}"
    assert response(c.get(P + "dashboard"))["next_step"] == "select_expertise"
    selections = dict(exam_category_ids=[key(Category, "BANKING")], exam_ids=[key(Exam, "IBPS_PO")],
                      subject_ids=[key(Subject, "QUANT")], language_ids=[key(Language, "en")])
    response(c.put(P + "expertise", json=selections))
    for change in [dict(exam_category_ids=[key(Category, "SSC")]), dict(subject_ids=[key(Subject, "GK")]),
                   dict(exam_ids=[9999999]), dict(language_ids=[1, 1])]:
        assert c.put(P + "expertise", json=selections | change).status_code == 422
    assert response(c.get(P + "subjects"))[0]["code"] == "QUANT"
    assert response(c.get(P + "expertise"))["languages"][0]["code"] == "en"
    return c


def test_individual_skips_profile_and_uploads(selected_expertise, monkeypatch):
    c = selected_expertise
    defaults = Settings.model_fields["partner_required_documents"].get_default()
    assert defaults == {"individual": [], "institute": [], "publisher": [], "organization": []}
    monkeypatch.setattr(settings, "partner_required_documents", defaults)
    monkeypatch.setattr(settings, "partner_storage", "disabled")
    state = response(c.get(P + "onboarding-status"))
    assert state["can_submit"] and state["next_step"] == "submit_for_approval"
    assert state["required_documents"] == state["missing_fields"] == []
    assert state["completion_percentage"] == 100
    assert state["profile_completed"] and state["steps"]["profile"]
    response(c.post(P + "submit-for-approval"))
    assert response(c.get(c.admin_url + "/documents", headers=c.admin)) == []
    response(c.patch(c.admin_url + "/reject", headers=c.admin, json={"reason": "Check expertise"}))
    assert response(c.get(P + "approval-status"))["next_step"] == "resubmit"
    response(c.post(P + "resubmit"))
    response(c.patch(c.admin_url + "/approve", headers=c.admin))
    public = response(c.get(c.public_url))
    assert public["logo_url"] is None and public["display_name"] == SIGNUP["name"]
    results = response(c.get(API + "partners", params={"q": SIGNUP["name"]}))
    assert any(p["id"] == c.partner_id and p["display_name"] == SIGNUP["name"] for p in results["items"])


@pytest.fixture
def application(selected_expertise):
    c = selected_expertise
    response(c.patch(P + "profile", json=PROFILE))
    assert c.post(P + "submit-for-approval").status_code == 422
    response(c.post(P + "profile/logo", files={"file": image()}), 201)
    c.doc_id = upload(c)
    assert response(c.get(P + "onboarding-status"))["can_submit"]
    response(c.post(P + "submit-for-approval"))
    assert c.get(c.public_url).status_code == 404
    assert c.patch(P + "profile", json=PROFILE).status_code == 409
    assert c.delete(P + f"documents/{c.doc_id}").status_code == 409
    return c


def test_review_lifecycle(application):
    c = application
    def review(action, **kw):
        return c.patch(c.admin_url + "/" + action, headers=c.admin, **kw)

    assert response(c.get(A + "partners/summary", headers=c.admin))["pending_review"] >= 1
    assert response(c.get(A + "partners?status=pending_review&q=Demo", headers=c.admin))["total"] >= 1
    assert response(c.get(c.admin_url, headers=c.admin))["user"]["email"] == SIGNUP["email"]
    assert response(c.get(c.admin_url + "/documents", headers=c.admin))[0]["id"] == c.doc_id
    assert review("approve").status_code == 409
    doc_url = A + f"partner-documents/{c.doc_id}"
    assert c.get(doc_url + "/download", headers=c.admin).content == image()[1]
    response(c.patch(doc_url + "/reject", headers=c.admin, json={"reason": "Unreadable"}))
    assert response(c.get(P + "approval-status"))["status"] == "rejected"
    assert c.post(P + "resubmit").status_code == 422
    response(c.delete(P + f"documents/{c.doc_id}"))
    replacement = upload(c)
    response(c.post(P + "resubmit"))
    response(c.patch(A + f"partner-documents/{replacement}/verify", headers=c.admin))
    response(review("approve", json={"remarks": "Checked"}))
    assert review("approve").status_code == 409
    public = response(c.get(c.public_url))
    assert public["display_name"] == "Demo" and "email" not in public and "user" not in public
    matches = response(c.get(API + "partners", params={"q": SIGNUP["name"]}))
    assert all(p["id"] != c.partner_id for p in matches["items"])
    assert "address_line1" not in public and "rejection_reason" not in public
    assert c.get(c.public_url + "/logo").headers["content-type"] == "image/png"
    assert response(c.get(P + "dashboard"))["can_create_content"]
    response(review("suspend", json={"reason": "Review requested"}))
    assert c.get(c.public_url + "/logo").status_code == 404
    assert not response(c.get(P + "dashboard"))["can_create_content"]
    assert response(c.get(API + "partners?q=Demo"))["total"] == 0
    response(review("reactivate"))
    events = response(c.get(P + "approval-history"))
    assert events == response(c.get(c.admin_url + "/history", headers=c.admin))
    assert [e["new_status"] for e in events] == [
        "draft", "pending_review", "rejected", "pending_review", "approved", "suspended", "approved"]


def test_reject_and_revalidate(application):
    c = application
    assert c.patch(c.admin_url + "/reject", headers=c.admin, json={"reason": "  "}).status_code == 422
    response(c.patch(c.admin_url + "/reject", headers=c.admin, json={"reason": "Update profile"}))
    response(c.patch(P + "profile", json={"description": "New description"}))
    c.conn.execute(Language.__table__.update().where(Language.code == "en").values(is_active=False))
    assert c.post(P + "resubmit").status_code == 422
    c.conn.execute(User.__table__.update().where(User.email == SIGNUP["email"]).values(is_active=False))
    assert c.get(P + "profile").status_code == 401
