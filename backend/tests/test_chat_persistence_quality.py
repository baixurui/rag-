import asyncio
from importlib import reload

from fastapi.testclient import TestClient

from app.main import app
from app.services import rag_service
from app.services.auth_service import reset_user_store
from app.services.knowledge_base_service import reset_kb_store


def _run(coro):
    return asyncio.run(coro)


def _auth_headers(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "secret123"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_kb(client: TestClient, headers: dict[str, str], name: str = "测试知识库") -> str:
    return client.post("/api/v1/knowledge-bases", json={"name": name}, headers=headers).json()["id"]


def test_chat_citations_do_not_pollute_document_list():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    client.post(f"/api/v1/chat/sessions/{session_id}/messages", json={"content": "请总结资料"}, headers=headers)

    documents = client.get(f"/api/v1/knowledge-bases/{kb_id}/documents", headers=headers)
    assert documents.status_code == 200
    assert documents.json() == []


def test_chat_citations_survive_restart():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    client.post(f"/api/v1/chat/sessions/{session_id}/messages", json={"content": "请总结资料"}, headers=headers)

    reload(rag_service)
    fresh_client = TestClient(app)
    messages = fresh_client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=headers)

    assert messages.status_code == 200
    assert len(messages.json()) >= 1


def test_dashboard_summary_uses_persisted_data():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    client.post(f"/api/v1/chat/sessions/{session_id}/messages", json={"content": "请总结资料"}, headers=headers)

    summary = client.get("/api/v1/dashboard/summary", headers=headers)
    assert summary.status_code == 200
    kpis = {item["key"]: item for item in summary.json()["kpis"]}
    assert kpis["documents"]["value"] == "0"
    assert kpis["api_calls_today"]["value"] == "1"


def test_build_rag_messages_excludes_current_and_empty_pending_messages():
    from app.db.session import session_scope
    from app.models.chat import ChatMessage, ChatSession, MessageRole, MessageStatus
    from app.services.rag_context import build_rag_messages

    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]

    async def _seed_and_build():
        async with session_scope() as db:
            session = ChatSession(id="session-1", owner_id=user_id, title="测试", kb_ids=[])
            db.add(session)
            await db.flush()
            db.add_all([
                ChatMessage(
                    id="old-user",
                    session_id="session-1",
                    owner_id=user_id,
                    role=MessageRole.USER,
                    content="上一轮问题",
                    status=MessageStatus.COMPLETED,
                ),
                ChatMessage(
                    id="old-assistant",
                    session_id="session-1",
                    owner_id=user_id,
                    role=MessageRole.ASSISTANT,
                    content="上一轮回答",
                    status=MessageStatus.COMPLETED,
                ),
                ChatMessage(
                    id="current-user",
                    session_id="session-1",
                    owner_id=user_id,
                    role=MessageRole.USER,
                    content="当前问题",
                    status=MessageStatus.COMPLETED,
                ),
                ChatMessage(
                    id="pending-assistant",
                    session_id="session-1",
                    owner_id=user_id,
                    role=MessageRole.ASSISTANT,
                    content="",
                    status=MessageStatus.PENDING,
                ),
            ])
            await db.flush()
            return await build_rag_messages(
                "session-1",
                "当前问题",
                [],
                db,
                exclude_message_ids={"current-user", "pending-assistant"},
            )

    messages = _run(_seed_and_build())
    contents = [m["content"] for m in messages]
    assert "上一轮问题" in contents
    assert "上一轮回答" in contents
    assert contents.count("当前问题") == 1
    assert "" not in contents


def test_list_messages_serializes_feedback_value():
    from app.db.session import session_scope
    from app.models.chat import ChatMessage, ChatSession, MessageRole, MessageStatus
    from app.models.feedback import Feedback, FeedbackValue
    from app.services.rag_service import list_messages

    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]

    async def _seed_and_load():
        async with session_scope() as db:
            db.add(ChatSession(id="session-feedback", owner_id=user_id, title="测试", kb_ids=[]))
            await db.flush()
            db.add(ChatMessage(
                id="assistant-feedback",
                session_id="session-feedback",
                owner_id=user_id,
                role=MessageRole.ASSISTANT,
                content="回答",
                status=MessageStatus.COMPLETED,
            ))
            await db.flush()
            db.add(Feedback(
                id="feedback-1",
                message_id="assistant-feedback",
                owner_id=user_id,
                value=FeedbackValue.LIKE,
            ))
            await db.flush()
        user = type("U", (), {"id": user_id, "role": "USER"})()
        return await list_messages("session-feedback", user)

    messages = _run(_seed_and_load())
    assistant = messages[0]

    assert assistant.feedback == "LIKE"
