from importlib import reload

from fastapi.testclient import TestClient

from app.main import app
from app.services import auth_service


def test_pytest_uses_isolated_database_url() -> None:
    from app.core.config import get_settings

    assert get_settings().database_url.startswith("sqlite+aiosqlite:///file:testdb")


def test_register_creates_user_and_returns_access_token() -> None:
    client = TestClient(app)

    response = client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "email": "alice@example.com", "password": "secret123"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["access_token"]
    assert body["token_type"] == "bearer"
    assert body["user"]["username"] == "alice"
    assert body["user"]["role"] == "USER"
    assert "password" not in body["user"]
    assert "password_hash" not in body["user"]


def test_login_returns_token_for_registered_user() -> None:
    client = TestClient(app)
    client.post(
        "/api/v1/auth/register",
        json={"username": "bob", "email": "bob@example.com", "password": "secret123"},
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"username": "bob", "password": "secret123"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["access_token"]
    assert body["user"]["username"] == "bob"


def test_me_returns_current_user_from_bearer_token() -> None:
    client = TestClient(app)
    register_response = client.post(
        "/api/v1/auth/register",
        json={"username": "carol", "email": "carol@example.com", "password": "secret123"},
    )
    token = register_response.json()["access_token"]

    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["username"] == "carol"
    assert response.json()["role"] == "USER"


def test_login_rejects_wrong_password() -> None:
    client = TestClient(app)
    client.post(
        "/api/v1/auth/register",
        json={"username": "dave", "email": "dave@example.com", "password": "secret123"},
    )

    response = client.post(
        "/api/v1/auth/login",
        json={"username": "dave", "password": "wrong-password"},
    )

    assert response.status_code == 401
    assert response.json()["message"] == "用户名或密码错误"


def test_user_can_login_after_fresh_client_restart() -> None:
    client = TestClient(app)
    register = client.post(
        "/api/v1/auth/register",
        json={"username": "erin", "email": "erin@example.com", "password": "secret123"},
    )
    assert register.status_code == 201

    reload(auth_service)
    fresh_client = TestClient(app)
    response = fresh_client.post(
        "/api/v1/auth/login",
        json={"username": "erin", "password": "secret123"},
    )
    assert response.status_code == 200
    assert response.json()["user"]["username"] == "erin"
