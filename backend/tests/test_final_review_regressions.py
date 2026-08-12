import asyncio
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.auth_service import reset_user_store
from app.services.knowledge_base_service import reset_kb_store


def _run(coro):
    return asyncio.run(coro)


def _auth_headers(client: TestClient, username: str, role: str = "USER") -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "secret123"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_kb(client: TestClient, headers: dict[str, str], name: str = "测试知识库") -> str:
    return client.post("/api/v1/knowledge-bases", json={"name": name}, headers=headers).json()["id"]


def test_kb_document_count_tracks_create_and_delete():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[("files", ("a.docx", BytesIO(b"hello"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    doc_id = upload.json()["items"][0]["document"]["id"]
    after_upload = client.get(f"/api/v1/knowledge-bases/{kb_id}", headers=headers)
    assert after_upload.json()["document_count"] == 1
    assert after_upload.json()["count"] == 1

    delete_response = client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
    assert delete_response.status_code == 204
    after_delete = client.get(f"/api/v1/knowledge-bases/{kb_id}", headers=headers)
    assert after_delete.json()["document_count"] == 0
    assert after_delete.json()["count"] == 0


def test_chat_message_order_is_user_then_assistant():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    client.post(f"/api/v1/chat/sessions/{session_id}/messages", json={"content": "请总结资料"}, headers=headers)
    messages = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=headers)

    assert messages.status_code == 200
    assert [r.lower() if isinstance(r, str) else r for r in [item["role"] for item in messages.json()]] == ["user", "assistant"]


def test_reset_helpers_refuse_runtime_database(monkeypatch):
    from app.core.config import get_settings
    from app.db import session as db_session
    from app.services.auth_service import reset_user_store
    from app.services.document_service import reset_doc_store
    from app.services.knowledge_base_service import reset_kb_store
    from app.services.rag_service import reset_rag_store

    monkeypatch.setattr(get_settings(), "database_url", "sqlite:////root/autodl-tmp/my-rag/data/rag.db")
    db_session.reset_engine_cache()

    for reset in (reset_user_store, reset_kb_store, reset_doc_store, reset_rag_store):
        with pytest.raises(RuntimeError, match="Refusing to reset non-test database"):
            _run(reset())


def test_services_do_not_call_create_all_at_runtime(monkeypatch):
    from app.db.base import Base

    called = []

    def forbidden_create_all(*args, **kwargs):
        called.append(True)
        raise AssertionError("runtime create_all should not be called")

    monkeypatch.setattr(Base.metadata, "create_all", forbidden_create_all)

    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/register",
        json={"username": "runtime", "email": "runtime@example.com", "password": "secret123"},
    )
    assert response.status_code == 201

    token = response.json()["access_token"]
    dashboard = client.get("/api/v1/dashboard/summary", headers={"Authorization": f"Bearer {token}"})
    assert dashboard.status_code == 200
    assert called == []
