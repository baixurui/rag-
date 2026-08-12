import asyncio
from io import BytesIO

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.services.auth_service import reset_user_store
from app.services.document_service import reset_doc_store
from app.services.knowledge_base_service import reset_kb_store


def _run(coro):
    return asyncio.run(coro)


def test_autodl_vllm_default_endpoints_are_configured():
    settings = get_settings()
    assert "8001" in settings.vllm_embedding_base_url
    assert "8002" in settings.vllm_reranker_base_url
    assert "8000" in settings.vllm_llm_base_url


def test_figma_auth_contract():
    _run(reset_user_store())
    client = TestClient(app)

    register_response = client.post(
        "/api/v1/auth/register",
        json={"name": "王一鸣", "email": "wang@example.com", "password": "secret123"},
    )
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": "wang@example.com", "password": "secret123"},
    )

    assert register_response.status_code == 201
    assert register_response.json()["user"] == {
        "id": register_response.json()["user"]["id"],
        "name": "王一鸣",
        "email": "wang@example.com",
        "role": "USER",
    }
    assert login_response.status_code == 200
    assert login_response.json()["user"]["name"] == "王一鸣"


def test_figma_dashboard_and_kb_contract():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    token = client.post(
        "/api/v1/auth/register",
        json={"name": "Admin", "email": "admin@example.com", "password": "secret123"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    kb_response = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "研究中心", "scenarios": ["knowledge_base", "general_qa"]},
        headers=headers,
    )
    dashboard_response = client.get("/api/v1/dashboard/summary", headers=headers)

    assert kb_response.status_code == 201
    assert kb_response.json()["count"] == 0
    assert kb_response.json()["scenario"] == "knowledge_base"
    assert kb_response.json()["scenarios"] == ["knowledge_base", "general_qa"]
    assert dashboard_response.status_code == 200
    assert set(dashboard_response.json()) == {"kpis", "usageTrend", "knowledgeBaseDistribution"}


def test_figma_document_contract():
    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    token = client.post(
        "/api/v1/auth/register",
        json={"name": "User", "email": "user@example.com", "password": "secret123"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    kb_id = client.post("/api/v1/knowledge-bases", json={"name": "资料库"}, headers=headers).json()["id"]

    upload_response = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files={"file": ("sample.docx", BytesIO("# 标题\n\n正文内容".encode("utf-8")), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    accepted = upload_response.json()["items"][0]
    doc_id = accepted["document"]["id"]
    chunks_response = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers)
    diagnostics_response = client.get(f"/api/v1/documents/{doc_id}/diagnostics", headers=headers)
    reindex_response = client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers)

    assert upload_response.status_code == 202
    assert accepted["document"]["kb_id"] == kb_id
    assert accepted["document"]["filename"] == "sample.docx"
    assert accepted["job"]["status"] == "PENDING"
    assert set(chunks_response.json()) == {"document", "previewText", "chunks"}
    assert "chunkCount" in diagnostics_response.json()
    assert reindex_response.status_code == 202
    assert reindex_response.json()["job"]["id"] == accepted["job"]["id"]


def test_figma_chat_contract():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    token = client.post(
        "/api/v1/auth/register",
        json={"name": "User", "email": "chat@example.com", "password": "secret123"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    kb_id = client.post("/api/v1/knowledge-bases", json={"name": "问答库"}, headers=headers).json()["id"]

    session_response = client.post(
        "/api/v1/chat/sessions",
        json={"scenario": "knowledge_base", "knowledgeBaseId": kb_id},
        headers=headers,
    )
    session_id = session_response.json()["id"]

    rename_response = client.patch(
        f"/api/v1/chat/sessions/{session_id}", json={"title": "新标题"}, headers=headers
    )
    message_response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "请总结", "scenario": "knowledge_base"},
        headers=headers,
    )
    with client.stream(
        "GET",
        f"/api/v1/chat/sessions/{session_id}/stream?content=请总结",
        headers=headers,
    ) as stream_response:
        body = "".join(stream_response.iter_text())

    assert session_response.status_code == 201
    assert session_response.json()["knowledgeBaseId"] == kb_id
    assert rename_response.json()["title"] == "新标题"
    assert message_response.status_code == 200
    assert set(message_response.json()) == {"session", "userMessage", "assistantMessage"}
    assert message_response.json()["assistantMessage"]["role"] == "assistant"
    assert "event: delta" in body
    assert "event: done" in body
