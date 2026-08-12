import asyncio
import json

from fastapi.testclient import TestClient

from app.core.security import decode_token
from app.db.session import session_scope
from app.main import app
from app.models.user import User, UserRole
from app.services.auth_service import reset_user_store
from app.services.knowledge_base_service import reset_kb_store


def _run(coro):
    return asyncio.run(coro)


def _auth_headers(client: TestClient, username: str, role: str = "USER") -> dict[str, str]:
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


def test_admin_can_view_question_records():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    user_headers = _auth_headers(client, "alice")
    admin_headers = _auth_headers(client, "admin", role="ADMIN")

    kb_id = client.post("/api/v1/knowledge-bases", json={"name": "问答库"}, headers=user_headers).json()["id"]
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=user_headers
    ).json()["id"]

    # Use send_message (non-streaming) for full processing
    resp = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "请总结资料"},
        headers=user_headers,
    )
    assistant_id = resp.json()["assistantMessage"]["id"]

    client.put(
        f"/api/v1/messages/{assistant_id}/feedback",
        json={"value": "LIKE"},
        headers=user_headers,
    )

    response = client.get("/api/v1/admin/questions", headers=admin_headers)
    assert response.status_code == 200
    # Admin should see at least one record
    assert len(response.json()) >= 1


def test_admin_can_view_chat_audit_logs():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    user_headers = _auth_headers(client, "chat-audit-user")
    admin_headers = _auth_headers(client, "chat-audit-admin", role="ADMIN")
    session_id = client.post(
        "/api/v1/chat/sessions",
        json={"title": "日志测试", "kb_ids": []},
        headers=user_headers,
    ).json()["id"]

    response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "你好"},
        headers=user_headers,
    )
    assert response.status_code == 200

    logs = client.get("/api/v1/admin/audit-logs?action=chat", headers=admin_headers)
    assert logs.status_code == 200
    body = logs.json()
    assert len(body) == 1
    assert body[0]["action"] == "chat"
    detail = json.loads(body[0]["detail"])
    assert detail["session_id"] == session_id
    assert detail["question"] == "你好"
    assert detail["status"] == "completed"


def test_regular_user_cannot_access_admin_questions():
    _run(reset_user_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")

    response = client.get("/api/v1/admin/questions", headers=headers)
    assert response.status_code == 403
