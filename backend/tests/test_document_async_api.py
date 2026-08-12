import asyncio
from io import BytesIO

from fastapi.testclient import TestClient

from app.main import app
from app.services.auth_service import reset_user_store
from app.services.document_service import reset_doc_store
from app.services.knowledge_base_service import reset_kb_store


def _run(coro):
    return asyncio.run(coro)


def test_upload_and_reindex_return_persistent_jobs_without_inline_processing():
    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    token = client.post(
        "/api/v1/auth/register",
        json={
            "username": "alice",
            "email": "alice@example.com",
            "password": "secret123",
        },
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    kb_id = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "KB"},
        headers=headers,
    ).json()["id"]

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files={"file": ("guide.txt", BytesIO(b"hello"), "text/plain")},
    )

    assert upload.status_code == 202
    accepted = upload.json()["items"][0]
    assert accepted["document"]["parse_status"] == "PENDING"
    assert accepted["job"]["status"] == "PENDING"
    document_id = accepted["document"]["id"]
    job_id = accepted["job"]["id"]

    latest = client.get(
        f"/api/v1/documents/{document_id}/jobs/latest",
        headers=headers,
    )
    reindex = client.post(
        f"/api/v1/documents/{document_id}/reindex",
        headers=headers,
    )

    assert latest.status_code == 200
    assert latest.json()["id"] == job_id
    assert reindex.status_code == 202
    assert reindex.json()["job"]["id"] == job_id
