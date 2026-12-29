import pytest
from sqlalchemy import select

from app.database import User

password = "Demo@123"
student = dict(name="Student", email="Student@example.com", mobile="9876543210",
               password=password, confirm_password=password)


def login(client, identifier="9876543210", pwd=password):
    return client.post("login", json=dict(identifier=identifier, password=pwd))


def test_health(client):
    response = client.get("http://testserver/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("value", ["1234567", "123456789", "        ", "old-password"])
def test_password_length(client, value):
    data = student | dict(password=value, confirm_password=value)
    assert client.post("register", json=data).status_code == 422


def test_existing_long_password_login(client):
    from app.security import hasher
    assert client.post("register", json=student).status_code == 201
    client.conn.execute(User.__table__.update().where(User.mobile == "+919876543210")
                        .values(password_hash=hasher.hash("old-password")))
    assert login(client, pwd="old-password").status_code == 200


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
