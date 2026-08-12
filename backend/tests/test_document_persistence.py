import asyncio
from importlib import reload
from io import BytesIO

from fastapi.testclient import TestClient

from app.main import app
from app.services import document_pipeline, document_service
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


def test_document_preview_and_chunks_survive_restart(monkeypatch):
    async def fake_embed_texts(texts):
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(document_pipeline, "_embed_texts", fake_embed_texts)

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

    from app.schemas.document import ProcessRequest

    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    user = type("CurrentUser", (), {"id": user_id, "role": "USER"})()
    processed = _run(
        document_service.process_doc(
            doc_id,
            ProcessRequest(),
            user,
        )
    )
    assert processed.parse_status.value == "READY"

    reload(document_service)
    fresh_client = TestClient(app)
    preview = fresh_client.get(f"/api/v1/documents/{doc_id}/preview", headers=headers)
    chunks = fresh_client.get(f"/api/v1/documents/{doc_id}/chunks", headers=headers)

    assert preview.status_code == 200
    assert "hello" in preview.json()["content"]
    assert chunks.status_code == 200
    assert chunks.json()["chunks"]
