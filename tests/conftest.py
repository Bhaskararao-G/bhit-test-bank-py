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
