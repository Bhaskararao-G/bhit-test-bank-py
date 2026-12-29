import os
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", "sqlite://")
os.environ["DATABASE_TLS"] = os.getenv("TEST_DATABASE_TLS", "false")
os.environ["JWT_SECRET"] = secrets.token_hex(32)
os.environ["RATE_LIMIT_STORAGE"] = "memory://"

from app.database import Base, engine, get_db
from app.main import app, limiter

if engine.dialect.name == "sqlite":
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)


@pytest.fixture
def client():
    limiter.reset()
    with engine.connect() as conn:
        transaction = conn.begin()
        if conn.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN")

        def session():
            with Session(conn, expire_on_commit=False, join_transaction_mode="create_savepoint") as db:
                yield db

        app.dependency_overrides[get_db] = session
        try:
            with TestClient(app, base_url="http://testserver/api/v1/auth/") as c:
                c.conn = conn
                yield c
        finally:
            app.dependency_overrides.clear()
            if transaction.is_active:
                transaction.rollback()


@pytest.fixture
def approved_partner(client, tmp_path, monkeypatch):
    from sqlalchemy import select

    from app.catalog import Category, Exam, Language, Stage, Subject
    from app.config import settings
    from app.partner import Partner
    from app.seed import seed

    ROOT = "http://testserver/api/v1/partner/"

    def data(response, status=200):
        assert response.status_code == status, response.text[:300]
        return response.json()["data"]

    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.setattr(settings, "partner_file_dir", str(tmp_path))
    monkeypatch.setattr(settings, "partner_storage", "local")
    with Session(client.conn, join_transaction_mode="create_savepoint") as session:
        seed(session)
        session.commit()

    def key(model, code):
        return client.conn.scalar(select(model.id).filter_by(code=code, live=True))

    exam = key(Exam, "IBPS_PO")
    subject = key(Subject, "QUANT")
    en, te = key(Language, "en"), key(Language, "te")
    stage = client.conn.scalar(select(Stage.id).filter_by(exam_id=exam, code="PRELIMS", live=True))

    def account(email, mobile):
        creds = dict(email=email, mobile=mobile, name="Educator", password="Demo@123",
                     confirm_password="Demo@123", partner_type="individual")
        pid = data(client.post(ROOT + "auth/register", json=creds), 201)["partner_id"]
        token = data(client.post(ROOT + "auth/login", json=dict(
            identifier=email, password=creds["password"])))["access_token"]
        client.headers.update({"Authorization": "Bearer " + token})
        assert client.get(ROOT + "questions").status_code == 403
        data(client.put(ROOT + "expertise", json=dict(
            exam_category_ids=[key(Category, "BANKING")], exam_ids=[exam],
            subject_ids=[subject], language_ids=[en, te])))
        client.conn.execute(Partner.__table__.update().where(Partner.id == pid).values(status="approved"))
        return pid

    client.account = account
    client.pid = account("writer@example.com", "9876543210")
    client.key = key
    client.exam_id = exam
    client.stage_id = stage
    client.subject_id = subject
    client.language_ids = [en, te]
    return client


@pytest.fixture
def author(approved_partner):
    from app.catalog import Difficulty, QuestionType, Topic

    ROOT = "http://testserver/api/v1/partner"
    BANK = ROOT + "/questions"

    def data(res, status=200):
        assert res.status_code == status, res.text[:400]
        return res.json()["data"]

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
