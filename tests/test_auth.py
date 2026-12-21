import os
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL", "sqlite://")
os.environ["DATABASE_TLS"] = os.getenv("TEST_DATABASE_TLS", "false")
os.environ["JWT_SECRET"] = secrets.token_hex(32)
os.environ["RATE_LIMIT_STORAGE"] = "memory://"

from app.database import Base, User, engine, get_db
from app.main import app, limiter

if engine.dialect.name == "sqlite":
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)

path = "/api/v1/auth/"
password = "ExamplePass@123"
student = dict(name="Student", email="Student@example.com", mobile="9876543210",
               password=password, confirm_password=password)


@pytest.fixture
def client():
    limiter.reset()
    with engine.connect() as conn:
        transaction = conn.begin()

        def session():
            with Session(conn, expire_on_commit=False, join_transaction_mode="rollback_only") as db:
                yield db

        app.dependency_overrides[get_db] = session
        try:
            with TestClient(app, base_url="http://testserver" + path) as c:
                c.conn = conn
                yield c
        finally:
            app.dependency_overrides.clear()
            if transaction.is_active:
                transaction.rollback()


def login(client, identifier="9876543210", pwd=password):
    return client.post("login", json=dict(identifier=identifier, password=pwd))


def test_health(client):
    response = client.get("http://testserver/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_session(client):
    result = client.post("register", json=student)
    assert result.status_code == 201, result.text
    assert result.json()["data"]["role"] == "student"
    assert "password" not in result.text
    assert client.conn.scalar(select(User.password_hash)).startswith("$argon2id$")
    assert login(client, "STUDENT@example.com").status_code == 200
    tokens = login(client).json()["data"]
    access = tokens["access_token"]
    refresh = dict(refresh_token=tokens["refresh_token"])
    assert client.get("me", headers={"Authorization": "Bearer " + access}).json()["data"]["mobile"] == "+919876543210"
    assert client.get("me", headers={"Authorization": "Bearer " + tokens["refresh_token"]}).status_code == 401
    assert client.post("refresh", json=dict(refresh_token=access)).status_code == 401
    new = client.post("refresh", json=refresh).json()["data"]
    assert client.post("refresh", json=refresh).status_code == 401
    current = dict(refresh_token=new["refresh_token"])
    assert client.post("logout", json=current).status_code == 200
    assert client.post("refresh", json=current).status_code == 401


@pytest.mark.parametrize("change", [dict(mobile="+919876543210", email=None),
                                     dict(mobile="9988776655", email="student@example.com")])
def test_duplicate(client, change):
    assert client.post("register", json=student).status_code == 201
    assert client.post("register", json=student | change).status_code == 409


def test_login_denied(client):
    assert client.post("register", json=student | dict(email=None)).status_code == 201
    assert login(client, pwd="incorrect").status_code == 401
    assert login(client, "unknown@example.com").status_code == 401
    client.conn.execute(User.__table__.update().where(User.mobile == "+919876543210").values(is_active=False))
    assert login(client).status_code == 401


def test_validation_and_limit(client):
    for change in [dict(role="admin"), dict(mobile="abc"), dict(confirm_password="wrong"),
                   dict(email="invalid"), dict(password="tiny", confirm_password="tiny")]:
        response = client.post("register", json=student | change)
        assert response.status_code == 422
        assert password not in response.text
    assert client.post("register", json=student).status_code == 429
