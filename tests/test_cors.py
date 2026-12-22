import pytest


@pytest.mark.parametrize("origin", [
    "https://bhit-test-bank-ui-eight.vercel.app",
    "http://localhost:5173",
    "http://localhost:5174",
])
def test_frontend_cors(client, origin):
    response = client.options("login", headers={
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "PATCH" in response.headers["access-control-allow-methods"]
    assert "authorization" in response.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in response.headers

    response = client.get("me", headers={"Origin": origin, "Authorization": "Bearer invalid"})
    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize("origin", ["http://localhost:5175", "https://other.vercel.app"])
def test_other_origins_denied(client, origin):
    response = client.options("login", headers={
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
    })
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers
    response = client.get("http://testserver/health", headers={"Origin": origin})
    assert "access-control-allow-origin" not in response.headers
