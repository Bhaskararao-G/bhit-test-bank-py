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
