import asyncio
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.auth_service import reset_user_store
from app.services.document_service import reset_doc_store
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


def _process_now(
    client: TestClient,
    headers: dict[str, str],
    document_id: str,
):
    from app.schemas.document import ProcessRequest
    from app.services import document_service

    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    user = type("CurrentUser", (), {"id": user_id, "role": "USER"})()
    return _run(
        document_service.process_doc(
            document_id,
            ProcessRequest(),
            user,
        )
    )

def test_upload_files_creates_document_records():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)

    response = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[
            ("files", ("a.docx", BytesIO(b"hello"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("b.pdf", BytesIO(b"%PDF"), "application/pdf")),
        ],
    )

    assert response.status_code == 202
    body = [item["document"] for item in response.json()["items"]]
    assert [item["filename"] for item in body] == ["a.docx", "b.pdf"]
    assert {item["parse_status"] for item in body} == {"PENDING"}


def test_document_preview_and_chunks_are_scoped_to_owner():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    alice = _auth_headers(client, "alice")
    bob = _auth_headers(client, "bob")
    kb_id = _create_kb(client, alice)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=alice,
        files=[("files", ("a.docx", BytesIO(b"hello"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    doc_id = upload.json()["items"][0]["document"]["id"]

    assert client.get(f"/api/v1/documents/{doc_id}/preview", headers=bob).status_code == 403
    assert client.get(f"/api/v1/documents/{doc_id}/chunks", headers=bob).status_code == 403


def test_assigned_user_can_read_document_but_not_mutate_it():
    from app.db.session import session_scope
    from app.models.kb_admin import KbAdmin

    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    alice = _auth_headers(client, "alice")
    bob = _auth_headers(client, "bob")
    bob_id = client.get("/api/v1/auth/me", headers=bob).json()["id"]
    kb_id = _create_kb(client, alice)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=alice,
        files=[("files", ("shared.txt", BytesIO(b"shared preview"), "text/plain"))],
    )
    doc_id = upload.json()["items"][0]["document"]["id"]

    async def _assign() -> None:
        async with session_scope() as db:
            db.add(KbAdmin(user_id=bob_id, kb_id=kb_id))

    _run(_assign())

    preview = client.get(f"/api/v1/documents/{doc_id}/preview", headers=bob)
    download = client.get(f"/api/v1/documents/{doc_id}/download", headers=bob)

    assert preview.status_code == 200
    assert preview.json()["content"] == "shared preview"
    assert client.get(f"/api/v1/documents/{doc_id}/chunks", headers=bob).status_code == 200
    assert client.get(f"/api/v1/documents/{doc_id}/diagnostics", headers=bob).status_code == 200
    assert download.status_code == 200
    assert download.content == b"shared preview"
    assert client.delete(f"/api/v1/documents/{doc_id}", headers=bob).status_code == 403
    assert client.post(f"/api/v1/documents/{doc_id}/reindex", headers=bob).status_code == 403


def test_user_cannot_upload_to_another_users_knowledge_base():
    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    alice = _auth_headers(client, "alice")
    bob = _auth_headers(client, "bob")
    kb_id = _create_kb(client, alice)

    response = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=bob,
        files=[("files", ("a.txt", BytesIO(b"hello"), "text/plain"))],
    )

    assert response.status_code == 403


def test_process_request_rejects_force_error_field():
    from pydantic import ValidationError

    from app.schemas.document import ProcessRequest

    with pytest.raises(ValidationError):
        ProcessRequest.model_validate({"force_error": True})


def test_failed_processing_sets_failed_status(monkeypatch):
    from app.services import document_pipeline

    class FailingParser:
        def parse(self, file_path, content_type):
            raise RuntimeError("parser unavailable")

    monkeypatch.setitem(
        document_pipeline.parser_registry._items,
        "structured:application/pdf",
        FailingParser,
    )

    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[("files", ("broken.pdf", BytesIO(b"broken"), "application/pdf"))],
    )
    doc_id = upload.json()["items"][0]["document"]["id"]

    processed = _process_now(client, headers, doc_id)

    assert processed.parse_status.value == "FAILED"
    assert processed.parse_error == "parser unavailable"


def test_process_doc_saves_child_chunk_embeddings(monkeypatch):
    from app.models.document import DocumentChunk
    from app.services import document_pipeline, document_service

    async def fake_embed_texts(texts):
        return [[float(index + 1), float(len(text))] for index, text in enumerate(texts)]

    monkeypatch.setattr(document_pipeline, "_embed_texts", fake_embed_texts)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[("file", ("a.docx", BytesIO(b"hello"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )

    assert upload.status_code == 202
    doc_id = upload.json()["items"][0]["document"]["id"]
    _process_now(client, headers, doc_id)

    async def _load_embeddings_by_parent_flag():
        from app.db.session import session_scope
        from sqlalchemy import select
        async with session_scope() as db:
            parent_result = await db.execute(
                select(DocumentChunk).where(DocumentChunk.document_id == doc_id, DocumentChunk.is_parent == True)
            )
            child_result = await db.execute(
                select(DocumentChunk).where(DocumentChunk.document_id == doc_id, DocumentChunk.is_parent == False)
            )
            return (
                [chunk.embedding for chunk in parent_result.scalars().all()],
                [chunk.embedding for chunk in child_result.scalars().all()],
            )

    parent_embeddings, child_embeddings = _run(_load_embeddings_by_parent_flag())
    assert parent_embeddings
    assert all(embedding == [] for embedding in parent_embeddings)
    assert child_embeddings
    assert all(embedding for embedding in child_embeddings)



def test_process_doc_marks_failed_when_embedding_count_mismatches(monkeypatch):
    from app.models.document import DocumentChunk, DocumentStatus
    from app.services import document_pipeline, document_service

    attempted_out_of_range = False

    class ShortVectors:
        def __len__(self):
            return 0

        def __getitem__(self, index):
            nonlocal attempted_out_of_range
            if index >= len(self):
                attempted_out_of_range = True
                raise IndexError("vector count mismatch")
            return [1.0, 2.0]

    async def short_embed_texts(texts):
        return ShortVectors()

    monkeypatch.setattr(document_pipeline, "_embed_texts", short_embed_texts)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[("file", ("a.docx", BytesIO(b"hello"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )

    assert upload.status_code == 202
    doc_id = upload.json()["items"][0]["document"]["id"]
    _process_now(client, headers, doc_id)

    async def _load_status_and_embeddings():
        from app.db.session import session_scope
        from app.models.document import Document
        from sqlalchemy import select
        async with session_scope() as db:
            doc = await db.get(Document, doc_id)
            result = await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
            return doc.parse_status, doc.parse_error, [chunk.embedding for chunk in result.scalars().all()]

    parse_status, parse_error, embeddings = _run(_load_status_and_embeddings())
    assert parse_status == DocumentStatus.FAILED
    assert "Embedding count mismatch" in parse_error
    assert embeddings == []
    assert attempted_out_of_range is False



def test_process_doc_marks_failed_when_embedding_service_fails(monkeypatch):
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.services import document_pipeline, document_service

    async def fail_embed_texts(texts):
        raise RuntimeError("embedding unavailable")

    monkeypatch.setattr(document_pipeline, "_embed_texts", fail_embed_texts)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[("file", ("a.docx", BytesIO(b"hello"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )

    assert upload.status_code == 202
    doc_id = upload.json()["items"][0]["document"]["id"]
    _process_now(client, headers, doc_id)

    async def _load_status_and_embeddings():
        from app.db.session import session_scope
        from sqlalchemy import select
        async with session_scope() as db:
            doc = await db.get(Document, doc_id)
            result = await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
            return doc.parse_status, doc.parse_error, [chunk.embedding for chunk in result.scalars().all()]

    parse_status, parse_error, embeddings = _run(_load_status_and_embeddings())
    assert parse_status == DocumentStatus.FAILED
    assert "embedding unavailable" in parse_error
    assert embeddings == []


def test_document_chunk_has_embedding_default():
    from app.models.document import DocumentChunk

    chunk = DocumentChunk(
        id="chunk-1",
        document_id="doc-1",
        kb_id="kb-1",
        owner_id="user-1",
        chunk_index=0,
        content="正文",
        context_text="上下文正文",
        is_parent=True,
    )

    assert chunk.embedding == []


def test_spreadsheet_parser_uses_sync_parser_contract():
    import inspect

    from app.parsers.base import Parser
    from app.parsers.spreadsheet_parser import SpreadsheetParser

    parser = SpreadsheetParser()

    assert isinstance(parser, Parser)
    assert inspect.iscoroutinefunction(parser.parse) is False


def test_process_doc_runs_sync_parser_in_worker_thread(monkeypatch):
    from app.models.document import Document, DocumentStatus
    from app.parsers.base import ParsedDocument
    from app.services import document_pipeline, document_service
    from app.db.session import session_scope
    from threading import get_ident

    parser_thread_ids = []
    caller_thread_id = get_ident()

    class BlockingParser:
        def parse(self, file_path: str, content_type: str) -> ParsedDocument:
            parser_thread_ids.append(get_ident())
            return ParsedDocument(text="# 标题\n\n正文", title="a.txt")

    async def fake_embed_texts(texts):
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(document_pipeline, "_embed_texts", fake_embed_texts)
    monkeypatch.setattr(
        document_pipeline.parser_registry,
        "get",
        lambda content_type: BlockingParser,
    )

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]

    async def _seed_and_process():
        async with session_scope() as db:
            db.add(Document(
                id="doc-thread",
                kb_id=kb_id,
                owner_id=user_id,
                filename="a.txt",
                content_type="text/plain",
                storage_path=__file__,
                parse_status=DocumentStatus.PENDING,
            ))
        from app.schemas.document import ProcessRequest
        return await document_service.process_doc("doc-thread", ProcessRequest(), type("U", (), {"id": user_id, "role": "USER"})())

    doc = _run(_seed_and_process())

    assert doc.parse_status == DocumentStatus.READY
    assert parser_thread_ids
    assert parser_thread_ids[0] != caller_thread_id


def test_upload_guard_reads_only_file_header_for_signature_check():
    from app.services.upload_guard import check_upload

    class FakeUpload:
        filename = "a.pdf"
        content_type = "application/pdf"

        def __init__(self):
            self.read_sizes = []

        async def read(self, size: int = -1):
            self.read_sizes.append(size)
            return b"%PDF" if size != -1 else b"%PDF" + b"x" * (1024 * 1024)

        async def seek(self, offset: int):
            self.offset = offset

    upload = FakeUpload()

    result = _run(check_upload(upload))

    assert result.ok is True
    assert upload.read_sizes == [512]


def test_delete_doc_removes_external_vectors(monkeypatch):
    from app.services import document_service

    removed: list[str] = []

    class FakeStore:
        async def remove_document(self, document_id: str) -> None:
            removed.append(document_id)

    monkeypatch.setattr(document_service, "_get_vector_store", lambda: FakeStore())

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers)

    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[("files", ("a.docx", BytesIO(b"hello"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    doc_id = upload.json()["items"][0]["document"]["id"]

    response = client.delete(f"/api/v1/documents/{doc_id}", headers=headers)

    assert response.status_code == 204
    assert removed == [doc_id]
