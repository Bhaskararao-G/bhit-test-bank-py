import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.catalog import Subject
from app.database import User
from app.manage import create_admin
from app.schemas import Register
from app.seed import seed

API = "http://testserver/api/v1/"
ADMIN = API + "admin/"
PASSWORD = "ExamplePass@123"
LOGIN = {"identifier": "admin@example.com", "password": PASSWORD}


def setup_admin(client):
    with Session(client.conn, join_transaction_mode="create_savepoint") as db:
        create_admin(db, Register(name="Admin", mobile="9988776655", email=LOGIN["identifier"],
                                  password=PASSWORD, confirm_password=PASSWORD))
        db.commit()


@pytest.fixture
def admin(client):
    setup_admin(client)
    response = client.post(ADMIN + "auth/login", json=LOGIN)
    assert response.status_code == 200
    tokens = response.json()["data"]
    client.headers["Authorization"] = "Bearer " + tokens["access_token"]
    client.refresh = tokens["refresh_token"]
    return client


def post(client, name, **data):
    response = client.post(ADMIN + name, json=data)
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def items(client, path, **params):
    response = client.get(API + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]["items"]


def test_permissions(client):
    setup_admin(client)
    assert client.get(ADMIN + "subjects").status_code == 401
    assert client.post("login", json=LOGIN).status_code == 401
    student = dict(name="Student", mobile="9876543210", password=PASSWORD, confirm_password=PASSWORD)
    assert client.post("register", json=student).status_code == 201
    creds = dict(identifier=student["mobile"], password=PASSWORD)
    assert client.post(ADMIN + "auth/login", json=creds).status_code == 401
    token = client.post("login", json=creds).json()["data"]["access_token"]
    client.headers["Authorization"] = "Bearer " + token
    assert client.post(ADMIN + "tags", json=dict(name_en="Test", code="TEST")).status_code == 403
    client.conn.execute(update(User).where(User.role == "student").values(role="admin"))
    assert client.get(ADMIN + "tags").status_code == 401


def test_admin_refresh_and_disable(admin):
    data = admin.post("refresh", json={"refresh_token": admin.refresh}).json()["data"]
    assert data["user"]["role"] == "admin"
    admin.headers["Authorization"] = "Bearer " + data["access_token"]
    assert admin.get(ADMIN + "tags").status_code == 200
    admin.conn.execute(update(User).where(User.id == data["user"]["id"]).values(is_active=False))
    assert admin.get(ADMIN + "tags").status_code == 401
    assert admin.post("refresh", json={"refresh_token": data["refresh_token"]}).status_code == 401


def test_lifecycle(admin):
    name = dict(code="sample", name_en=" Sample ", name_te="నమూనా")
    subject = post(admin, "subjects", **name)
    path = f"subjects/{subject}"
    detail = admin.get(ADMIN + path).json()["data"]
    assert detail["code"] == "SAMPLE" and detail["created_by"]
    assert "created_by" not in admin.get(API + path).json()["data"]
    assert admin.post(ADMIN + "subjects", json=name).status_code == 409
    for body in [{}, {"name_en": None}, {"created_by": 10}, {"code": " "}, {"is_active": False}]:
        assert admin.patch(ADMIN + path, json=body).status_code == 422
    assert admin.patch(ADMIN + path, json={"name_te": None, "display_order": 5}).status_code == 200
    assert admin.patch(ADMIN + path + "/status", json={"is_active": False}).status_code == 200
    assert admin.get(API + path).status_code == 404
    assert items(admin, "subjects", q="SAMPLE") == []
    assert items(admin, "admin/subjects", q="sample", is_active=False)[0]["id"] == subject
    assert admin.delete(ADMIN + path).status_code == 200
    assert admin.get(ADMIN + path).status_code == 404
    assert admin.conn.scalar(select(Subject.deleted_at).where(Subject.id == subject))
    assert post(admin, "subjects", **name) != subject


def test_syllabus(admin):
    category = post(admin, "exam-categories", code="MOCK", name_en="Mock", slug="mock")
    exam = post(admin, "exams", exam_category_id=category, code="X", name_en="X", slug="x")
    stage = post(admin, "exam-stages", exam_id=exam, code="ONE", name_en="One")
    subject = post(admin, "subjects", code="MATH", name_en="Math")
    other = post(admin, "subjects", code="OTHER", name_en="Other")
    parent = post(admin, "topics", subject_id=subject, code="TOP", name_en="Arithmetic")
    child = post(admin, "topics", subject_id=subject, parent_id=parent, code="CHILD", name_en="Profit")
    bad_topic = post(admin, "topics", subject_id=other, code="TOP", name_en="Other")
    for invalid in (child, parent, bad_topic, 999999):
        assert admin.patch(ADMIN + f"topics/{parent}", json={"parent_id": invalid}).status_code == 422
    link = post(admin, "exam-subjects", stage_id=stage, subject_id=subject)
    assert admin.post(ADMIN + "exam-subjects", json=dict(stage_id=stage, subject_id=subject)).status_code == 409
    assert admin.post(ADMIN + "exam-topics", json=dict(exam_subject_id=link, topic_id=bad_topic)).status_code == 422
    mapping = post(admin, "exam-topics", exam_subject_id=link, topic_id=child)
    assert items(admin, "exams", category_id=category)[0]["id"] == exam
    assert items(admin, f"exams/{exam}/stages")[0]["id"] == stage
    assert items(admin, "subjects", exam_id=exam, stage_id=stage)[0]["id"] == subject
    assert items(admin, "topics", exam_id=exam, stage_id=stage, parent_id=parent)[0]["id"] == child
    assert items(admin, "exam-topics", subject_id=subject, q="profit")[0]["id"] == mapping
    assert items(admin, "exam-subjects", exam_id=exam, q="Math")[0]["id"] == link
    assert admin.delete(ADMIN + f"subjects/{subject}").status_code == 409
    assert admin.patch(ADMIN + f"exam-stages/{stage}/status", json={"is_active": False}).status_code == 409
    assert admin.delete(ADMIN + f"exam-topics/{mapping}").status_code == 200
    assert items(admin, "topics", stage_id=stage) == []


def test_seed_and_filters(client):
    with Session(client.conn, join_transaction_mode="create_savepoint") as db:
        seed(db)
        assert seed(db) == 0
        db.commit()
    for path in ("exam-categories", "exams", "exam-stages", "subjects", "topics", "exam-subjects",
                 "exam-topics", "languages", "difficulty-levels", "question-types", "tags"):
        assert items(client, path)
    assert items(client, "languages", sort_by="code", order="desc", page_size=1)[0]["code"] == "te"
    assert items(client, "languages", page=2, page_size=1)[0]["code"] == "te"
    assert items(client, "languages", q="తెలుగు")[0]["code"] == "te"
    assert client.get(API + "subjects?page_size=101").status_code == 422
    assert client.get(API + "subjects?is_active=false").status_code == 422
    assert client.get(API + "subjects?sort_by=unexpected").status_code == 422
    paths = client.get("http://testserver/openapi.json").json()["paths"]
    assert "post" in paths["/api/v1/admin/exam-topics"]
