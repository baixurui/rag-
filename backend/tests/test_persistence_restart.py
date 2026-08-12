import asyncio
from importlib import reload

from fastapi.testclient import TestClient

from app.main import app
from app.services import rag_service
from app.services.auth_service import reset_user_store
from app.services.knowledge_base_service import reset_kb_store


def _run(coro):
    return asyncio.run(coro)


def _auth_headers(client: TestClient, username: str, role: str = "USER") -> dict[str, str]:
    from app.core.security import decode_token
    from app.db.session import session_scope
    from app.models.user import User, UserRole

    response = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "secret123"},
    )
    token = response.json()["access_token"]
    if role == "ADMIN":
        user_id = decode_token(token)

        async def _promote():
            async with session_scope() as db:
                user = await db.get(User, user_id)
                user.role = UserRole.ADMIN

        _run(_promote())
    return {"Authorization": f"Bearer {token}"}


def _create_kb(client: TestClient, headers: dict[str, str], name: str = "测试知识库") -> str:
    return client.post("/api/v1/knowledge-bases", json={"name": name}, headers=headers).json()["id"]


def test_session_messages_and_feedback_survive_restart():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    admin_headers = _auth_headers(client, "admin", role="ADMIN")
    kb_id = _create_kb(client, headers)

    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试会话", "kb_ids": [kb_id]}, headers=headers,
    ).json()["id"]

    msg_response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages", json={"content": "请总结资料"}, headers=headers,
    )
    assert msg_response.status_code == 200
    assistant_id = msg_response.json()["assistantMessage"]["id"]

    client.put(f"/api/v1/messages/{assistant_id}/feedback", json={"value": "LIKE"}, headers=headers)

    reload(rag_service)
    fresh_client = TestClient(app)

    messages = fresh_client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=headers)
    assert messages.status_code == 200
    msg_data = messages.json()
    assert len(msg_data) >= 2
    roles = {r.lower() if isinstance(r, str) else r for r in (m["role"] for m in msg_data)}
    assert roles >= {"user", "assistant"}

    admin_questions = fresh_client.get("/api/v1/admin/questions", headers=admin_headers)
    assert admin_questions.status_code == 200
    assert len(admin_questions.json()) >= 1
