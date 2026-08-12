import asyncio

from fastapi.testclient import TestClient

from app.main import app
from app.services.auth_service import reset_user_store
from app.services.knowledge_base_service import reset_kb_store
from app.services.document_service import reset_doc_store


def _run(coro):
    return asyncio.run(coro)


def _auth_headers(client: TestClient, username: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "secret123"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create_kb(client: TestClient, headers: dict[str, str], name: str) -> str:
    return client.post("/api/v1/knowledge-bases", json={"name": name}, headers=headers).json()["id"]


def test_mock_llm_streams_text():
    from app.clients.llm_client import MockLLMClient

    async def _stream():
        chunks = []
        async for chunk in MockLLMClient().stream([], []):
            chunks.append(chunk)
        return chunks

    assert _run(_stream()) == ["这是基于知识库生成的回答。"]


def test_short_followups_are_not_treated_as_chitchat():
    from app.services.rag_service import _is_conversational

    assert _is_conversational("你好！") is True
    assert _is_conversational("谢谢") is True
    assert _is_conversational("为什么？") is False
    assert _is_conversational("它呢？") is False
    assert _is_conversational("多少？") is False


def test_chat_history_excludes_model_unavailable_fallbacks(monkeypatch):
    from app.models.chat import ChatMessage, MessageRole, MessageStatus
    from app.services.conversation_context import get_history
    from app.db.session import session_scope

    _run(reset_user_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    session_id = client.post("/api/v1/chat/sessions", json={"title": "测试", "kb_ids": []}, headers=headers).json()["id"]

    async def _seed_and_get_history():
        async with session_scope() as db:
            db.add(ChatMessage(
                session_id=session_id,
                owner_id=user_id,
                role=MessageRole.USER,
                content="D-甘露糖醇本身的特性是否容易引起虫损？",
                status=MessageStatus.COMPLETED,
            ))
            db.add(ChatMessage(
                session_id=session_id,
                owner_id=user_id,
                role=MessageRole.ASSISTANT,
                content="抱歉，模型服务暂时不可用，请稍后重试。(HTTPStatusError)",
                status=MessageStatus.COMPLETED,
            ))
            await db.flush()
        async with session_scope() as db:
            return await get_history(session_id, db)

    history = _run(_seed_and_get_history())

    assert history == [{"role": "user", "content": "D-甘露糖醇本身的特性是否容易引起虫损？"}]


def test_chat_history_character_budget_keeps_newest_messages():
    from datetime import datetime, timedelta

    from app.db.session import session_scope
    from app.models.chat import ChatMessage, MessageRole, MessageStatus
    from app.services.conversation_context import get_history

    _run(reset_user_store())
    client = TestClient(app)
    headers = _auth_headers(client, "history-budget")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    session_id = client.post(
        "/api/v1/chat/sessions",
        json={"title": "测试", "kb_ids": []},
        headers=headers,
    ).json()["id"]

    async def _seed_and_get_history():
        started = datetime(2026, 1, 1)
        async with session_scope() as db:
            db.add_all([
                ChatMessage(
                    session_id=session_id,
                    owner_id=user_id,
                    role=MessageRole.USER,
                    content="旧消息",
                    status=MessageStatus.COMPLETED,
                    created_at=started,
                ),
                ChatMessage(
                    session_id=session_id,
                    owner_id=user_id,
                    role=MessageRole.USER,
                    content="最新消息",
                    status=MessageStatus.COMPLETED,
                    created_at=started + timedelta(seconds=1),
                ),
            ])
            await db.flush()
        async with session_scope() as db:
            return await get_history(session_id, db, max_chars=4)

    history = _run(_seed_and_get_history())

    assert history == [{"role": "user", "content": "最新消息"}]


def test_llm_client_caps_completion_tokens_to_leave_prompt_budget(monkeypatch):
    from app.clients.llm_client import LLMClient

    captured_payload = {}

    class FakeStreamResponse:
        def raise_for_status(self):
            pass

        async def aiter_lines(self):
            yield 'data: {"choices":[{"delta":{"content":"回答"}}]}'
            yield 'data: [DONE]'

    class FakeStreamContext:
        async def __aenter__(self):
            return FakeStreamResponse()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class FakeAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def stream(self, method, url, json, headers):
            captured_payload.update(json)
            return FakeStreamContext()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    messages = [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "资料" * 3000},
    ]

    async def _collect():
        chunks = []
        async for chunk in LLMClient("http://llm", "qwen2.5-7B").stream(messages, []):
            chunks.append(chunk)
        return chunks

    assert _run(_collect()) == ["回答"]
    assert captured_payload["max_tokens"] <= 1024


def test_llm_client_retries_context_overflow_with_reduced_completion_budget():
    import httpx

    from app.clients.llm_client import LLMClient

    payloads = []

    class FakeStreamResponse:
        def __init__(self, status_code):
            self.status_code = status_code

        def raise_for_status(self):
            if self.status_code == 400:
                raise httpx.HTTPStatusError(
                    "context overflow",
                    request=httpx.Request("POST", "http://llm/v1/chat/completions"),
                    response=httpx.Response(400),
                )

        async def aread(self):
            return b"{\"error\":{\"message\":\"maximum context length is 4096 tokens; prompt contains at least 3073 input tokens\"}}"

        async def aiter_lines(self):
            yield "data: {\"choices\":[{\"delta\":{\"content\":\"answer\"}}]}"
            yield "data: [DONE]"

    class FakeStreamContext:
        def __init__(self, response):
            self.response = response

        async def __aenter__(self):
            return self.response

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class FakeClient:
        def stream(self, method, url, json, headers):
            payloads.append(dict(json))
            status_code = 400 if len(payloads) == 1 else 200
            return FakeStreamContext(FakeStreamResponse(status_code))

    async def _collect():
        chunks = []
        client = LLMClient("http://llm", "qwen2.5-7B", client=FakeClient())
        async for chunk in client.stream([{"role": "user", "content": "query"}], []):
            chunks.append(chunk)
        return chunks

    assert _run(_collect()) == ["answer"]
    assert [payload["max_tokens"] for payload in payloads] == [1024, 512]


def test_discover_all_keeps_llm_registry_on_streaming_client(monkeypatch):
    from app.core.config import get_settings
    from app.registries import discover_all
    from app.services.rag_components import get_llm_client

    monkeypatch.setattr(get_settings(), "rag_mode", "real")
    discover_all()

    client = get_llm_client()
    assert client.__class__.__name__ == "LLMClient"
    assert hasattr(client, "stream")


def test_mock_embedding_returns_vectors():
    from app.clients.embedding_client import MockEmbeddingClient

    async def _embed():
        return await MockEmbeddingClient().embed(["hello", "world"])

    vectors = _run(_embed())
    assert len(vectors) == 2
    assert vectors[0][0] == float(len("hello"))


def test_mock_reranker_scores_documents():
    from app.clients.reranker_client import MockRerankerClient

    async def _rerank():
        return await MockRerankerClient().rerank("query", ["doc a", "doc b"])

    results = _run(_rerank())
    assert len(results) == 2
    assert results[0].score >= results[1].score


def test_vector_store_filters_by_owner_and_kb():
    from app.vector_stores.base import SearchFilters, VectorChunk
    from app.vector_stores.qdrant_store import MemoryStore

    store = MemoryStore()
    _run(store.upsert([
        VectorChunk(id="1", owner_id="alice", kb_id="kb-a", document_id="doc-a", content="苹果", vector=[1.0]),
        VectorChunk(id="2", owner_id="bob", kb_id="kb-b", document_id="doc-b", content="苹果", vector=[1.0]),
    ]))
    _run(store.activate_document_version("doc-a", 0))
    _run(store.activate_document_version("doc-b", 0))

    results = _run(
        store.search(
            [1.0],
            SearchFilters(owner_id="alice", kb_ids=["kb-a"]),
            top_k=10,
        )
    )
    assert [c.id for c in results] == ["1"]


def test_milvus_store_is_not_registered_until_implemented():
    from app.registries import discover_all, vector_store_registry

    discover_all()

    assert "milvus" not in vector_store_registry


def test_qdrant_store_upserts_child_metadata(monkeypatch):
    from app.vector_stores.base import SearchFilters, VectorChunk
    from app.vector_stores import qdrant_store

    calls = {}

    class Collections:
        collections = []

    class FakeClient:
        def __init__(self, url):
            calls["url"] = url

        async def get_collections(self):
            return Collections()

        async def create_collection(self, collection_name, vectors_config):
            calls["create_collection"] = (collection_name, vectors_config.size)

        async def upsert(self, collection_name, points, wait):
            calls["upsert"] = (collection_name, points, wait)

        async def set_payload(self, **kwargs):
            calls["set_payload"] = kwargs

        async def delete(self, **kwargs):
            calls["delete"] = kwargs

        async def search(
            self,
            collection_name,
            query_vector,
            query_filter,
            limit,
            with_payload,
        ):
            calls["search"] = (
                collection_name,
                query_vector,
                query_filter,
                limit,
                with_payload,
            )
            return []

    monkeypatch.setattr(qdrant_store, "AsyncQdrantClient", FakeClient)

    store = qdrant_store.QdrantStore(
        url="http://qdrant",
        collection="chunks",
        dimension=2,
    )

    async def exercise_store():
        await store.upsert([
            VectorChunk(
                id="vector-1",
                chunk_id="chunk-1",
                owner_id="alice",
                kb_id="kb-a",
                document_id="doc-a",
                parent_id="parent-1",
                content="苹果",
                vector=[1.0, 0.0],
                index_version=1,
            )
        ])
        await store.activate_document_version("doc-a", 1)
        await store.search(
            [1.0, 0.0],
            SearchFilters(owner_id="alice", kb_ids=["kb-a"]),
            top_k=3,
        )

    _run(exercise_store())

    assert calls["url"] == "http://qdrant"
    assert calls["create_collection"] == ("chunks", 2)
    collection_name, points, wait = calls["upsert"]
    assert collection_name == "chunks"
    assert wait is True
    assert points[0].payload["chunk_id"] == "chunk-1"
    assert points[0].payload["parent_id"] == "parent-1"
    assert points[0].payload["index_version"] == 1
    assert points[0].payload["active"] is False
    assert calls["set_payload"]["payload"] == {"active": True}
    assert calls["search"][3] == 3


def test_qdrant_existing_collection_vector_size_mismatch_raises(monkeypatch):
    import pytest
    from app.vector_stores import qdrant_store

    class VectorConfig:
        size = 1024
        distance = "Cosine"

    class Params:
        vectors = VectorConfig()

    class Config:
        params = Params()

    class CollectionInfo:
        config = Config()

    class Collection:
        name = "chunks"

    class Collections:
        collections = [Collection()]

    class FakeClient:
        def __init__(self, url):
            self.url = url

        async def get_collections(self):
            return Collections()

        async def get_collection(self, collection_name):
            return CollectionInfo()

    monkeypatch.setattr(qdrant_store, "AsyncQdrantClient", FakeClient)
    store = qdrant_store.QdrantStore(
        url="http://qdrant",
        collection="chunks",
        dimension=768,
    )

    with pytest.raises(RuntimeError, match="vector size mismatch"):
        _run(store._ensure_collection())


def test_user_cannot_create_session_with_inaccessible_knowledge_base():
    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    alice = _auth_headers(client, "alice")
    bob = _auth_headers(client, "bob")
    kb_id = _create_kb(client, alice, "私有库")

    response = client.post(
        "/api/v1/chat/sessions",
        json={"title": "测试", "kb_ids": [kb_id]},
        headers=bob,
    )

    assert response.status_code == 403


def test_assigned_user_retrieval_uses_authorized_kb_scope_not_document_owner(monkeypatch):
    from app.db.session import session_scope
    from app.models.kb_admin import KbAdmin
    from app.models.user import User
    from app.services import rag_service

    _run(reset_user_store())
    _run(reset_kb_store())
    client = TestClient(app)
    alice = _auth_headers(client, "alice")
    bob = _auth_headers(client, "bob")
    bob_id = client.get("/api/v1/auth/me", headers=bob).json()["id"]
    kb_id = _create_kb(client, alice, "共享库")

    async def _assign_and_load_user():
        async with session_scope() as db:
            db.add(KbAdmin(user_id=bob_id, kb_id=kb_id))
            user = await db.get(User, bob_id)
            db.expunge(user)
            return user

    user = _run(_assign_and_load_user())
    captured = {}

    class Retriever:
        async def retrieve(self, content, kb_ids, owner_id=None, history=None):
            captured["owner_id"] = owner_id
            captured["kb_ids"] = kb_ids
            return []

    monkeypatch.setattr(
        rag_service,
        "_get_retriever",
        lambda: Retriever(),
    )
    session = type("Session", (), {"kb_ids": [kb_id]})()
    context, citations = _run(
        rag_service._build_context(session, "请总结共享资料", user)
    )

    assert context == []
    assert citations == []
    assert captured["kb_ids"] == [kb_id]
    assert captured["owner_id"] is None


def test_real_mode_refuses_when_selected_kb_has_no_retrieved_context(monkeypatch):
    from app.core.config import get_settings
    from app.services import rag_service

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers, "运输风险知识库")
    session_id = client.post(
        "/api/v1/chat/sessions",
        json={"title": "测试", "kb_ids": [kb_id]},
        headers=headers,
    ).json()["id"]

    monkeypatch.setattr(get_settings(), "rag_mode", "real")

    class EmptyRetriever:
        async def retrieve(self, content, kb_ids, owner_id=None, history=None):
            assert kb_ids == [kb_id]
            return []

    async def fail_if_llm_called(messages, max_tokens=1024):
        raise AssertionError("LLM should not be called without current KB context")
        yield ""

    monkeypatch.setattr(rag_service, "_get_retriever", lambda: EmptyRetriever())
    monkeypatch.setattr(rag_service, "_stream_llm", fail_if_llm_called)

    response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "请回答金融数据库中的利润率指标"},
        headers=headers,
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["assistantMessage"]["content"] == rag_service.NO_CONTEXT_ANSWER
    assert payload["assistantMessage"]["citations"] == []


def test_build_context_passes_recent_history_for_short_followup(monkeypatch):
    from app.models.user import User, UserRole
    from app.services import rag_service

    captured = {}
    expected_history = [
        {"role": "user", "content": "介绍一下国电电力"},
        {"role": "assistant", "content": "国电电力是一家电力企业"},
    ]

    class Retriever:
        async def retrieve(self, content, kb_ids, owner_id=None, history=None):
            captured["content"] = content
            captured["history"] = history
            return []

    async def load_history(*_args, **kwargs):
        captured["exclude_message_ids"] = kwargs.get("exclude_message_ids")
        return expected_history

    async def allow_kb(*_args):
        return None

    monkeypatch.setattr(rag_service, "_get_retriever", lambda: Retriever())
    monkeypatch.setattr(rag_service, "get_history", load_history)
    monkeypatch.setattr(rag_service, "get_kb", allow_kb)
    session = type(
        "Session", (), {"id": "session-1", "kb_ids": ["kb-1"]}
    )()
    user = User(
        id="user-1",
        username="alice",
        email="alice@example.com",
        role=UserRole.USER,
    )

    context, citations = _run(
        rag_service._build_context(
            session,
            "它呢？",
            user,
            exclude_message_ids={"current-user", "pending-assistant"},
        )
    )

    assert context == []
    assert citations == []
    assert captured["content"] == "它呢？"
    assert captured["history"] == expected_history
    assert captured["exclude_message_ids"] == {
        "current-user",
        "pending-assistant",
    }


def test_build_context_caps_each_reference_chunk_for_model_context(monkeypatch):
    from app.retrievers.base import RetrievedChunk
    from app.services import rag_service
    from app.models.user import User, UserRole
    from app.core.config import get_settings

    class Retriever:
        async def retrieve(self, content, kb_ids, owner_id=None, history=None):
            return [
                RetrievedChunk(
                    document_id="doc-1",
                    chunk_id="chunk-1",
                    content="短内容",
                    context_text="长资料" * 500,
                    score=1.0,
                )
            ]

    monkeypatch.setattr(rag_service, "_get_retriever", lambda: Retriever())
    async def allow_kb(*_args):
        return None

    monkeypatch.setattr(rag_service, "get_kb", allow_kb)
    monkeypatch.setattr(get_settings(), "rerank_top_k", 1)
    session = type("Session", (), {"kb_ids": ["kb-1"]})()
    user = User(id="user-1", username="alice", email="alice@example.com", role=UserRole.USER)

    context, _ = _run(rag_service._build_context(session, "请总结这份合同内容", user))

    assert len(context[0]["content"]) <= 900


def test_build_context_uses_rerank_top_k(monkeypatch):
    from app.retrievers.base import RetrievedChunk
    from app.services import rag_service
    from app.models.user import User, UserRole
    from app.core.config import get_settings

    class Retriever:
        async def retrieve(self, content, kb_ids, owner_id=None, history=None):
            return [
                RetrievedChunk(
                    document_id=f"doc-{index}",
                    chunk_id=f"chunk-{index}",
                    content=f"content-{index}",
                    context_text=f"ctx-{index}",
                    score=1.0,
                )
                for index in range(3)
            ]

    monkeypatch.setattr(rag_service, "_get_retriever", lambda: Retriever())
    async def allow_kb(*_args):
        return None

    monkeypatch.setattr(rag_service, "get_kb", allow_kb)
    monkeypatch.setattr(get_settings(), "rerank_top_k", 3)
    session = type("Session", (), {"kb_ids": ["kb-1"]})()
    user = User(id="user-1", username="alice", email="alice@example.com", role=UserRole.USER)

    context, citations = _run(rag_service._build_context(session, "请总结这份合同内容", user))

    assert len(context) == 3
    assert len(citations) == 3


def test_chat_stream_returns_delta_and_done_events():
    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers, "问答库")
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        json={"content": "请总结资料"},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert "event: delta" in body
    assert "event: done" in body


def test_stream_chat_embeds_only_query_when_chunk_embeddings_exist(monkeypatch):
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.services import rag_service
    from app.db.session import session_scope

    calls = []

    async def fake_embed(texts):
        calls.append(list(texts))
        assert texts == ["变压器直流电阻"]
        return [[1.0, 0.0]]

    async def fake_rerank(query, documents):
        return [{"index": 0, "score": 0.9}]

    async def fake_stream_llm(messages, max_tokens=1024):
        yield "回答"

    monkeypatch.setattr(rag_service, "_embed", fake_embed)
    monkeypatch.setattr(rag_service, "_rerank", fake_rerank)
    monkeypatch.setattr(rag_service, "_stream_llm", fake_stream_llm)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers, "问答库")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    async def _seed():
        async with session_scope() as db:
            db.add(Document(
                id="doc-1",
                kb_id=kb_id,
                owner_id=user_id,
                filename="a.docx",
                parse_status=DocumentStatus.PARSED,
            ))
            db.add(DocumentChunk(
                id="chunk-1",
                document_id="doc-1",
                kb_id=kb_id,
                owner_id=user_id,
                chunk_index=0,
                content="变压器直流电阻资料",
                context_text="变压器直流电阻资料",
                is_parent=True,
                embedding=[1.0, 0.0],
            ))

    _run(_seed())

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        json={"content": "变压器直流电阻"},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert "回答" in body
    assert calls == [["变压器直流电阻"]]


def test_stream_chat_uses_sparse_rerank_result_for_context_and_citation(monkeypatch):
    from app.db.session import session_scope
    from app.models.chat import Citation, ChatMessage, MessageRole
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.services import rag_service
    from sqlalchemy import select

    captured_messages = []
    done_payload = None

    async def fake_embed(texts):
        assert texts == ["变压器直流电阻"]
        return [[1.0, 0.0]]

    async def fake_rerank(query, documents):
        assert documents == ["变压器直流电阻资料一", "变压器直流电阻资料二"]
        return [{"index": 1, "score": 0.95}]

    async def fake_stream_llm(messages, max_tokens=1024):
        captured_messages.extend(messages)
        yield "回答"

    monkeypatch.setattr(rag_service, "_embed", fake_embed)
    monkeypatch.setattr(rag_service, "_rerank", fake_rerank)
    monkeypatch.setattr(rag_service, "_stream_llm", fake_stream_llm)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers, "问答库")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    async def _seed():
        async with session_scope() as db:
            db.add(Document(
                id="doc-1",
                kb_id=kb_id,
                owner_id=user_id,
                filename="a.docx",
                parse_status=DocumentStatus.PARSED,
            ))
            db.add_all([
                DocumentChunk(
                    id="chunk-1",
                    document_id="doc-1",
                    kb_id=kb_id,
                    owner_id=user_id,
                    chunk_index=0,
                    content="变压器直流电阻资料一",
                    context_text="变压器直流电阻资料一",
                    is_parent=True,
                    embedding=[1.0, 0.0],
                ),
                DocumentChunk(
                    id="chunk-2",
                    document_id="doc-1",
                    kb_id=kb_id,
                    owner_id=user_id,
                    chunk_index=1,
                    content="变压器直流电阻资料二",
                    context_text="变压器直流电阻资料二",
                    is_parent=True,
                    embedding=[0.9, 0.1],
                ),
            ])

    _run(_seed())

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        json={"content": "变压器直流电阻"},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert "回答" in body
    for line in body.splitlines():
        if line.startswith("data: ") and '"message_id"' in line:
            done_payload = __import__("json").loads(line[6:])
            break
    assert done_payload is not None
    user_message = captured_messages[-1]["content"]
    assert "[1] 变压器直流电阻资料二" in user_message
    assert "变压器直流电阻资料一" not in user_message

    async def _check():
        async with session_scope() as db:
            message = await db.get(ChatMessage, done_payload["message_id"])
            assert message is not None
            citations = list((await db.execute(select(Citation).where(Citation.message_id == message.id))).scalars().all())
            assert len(citations) == 1
            citation = citations[0]
            assert citation.document_id == "doc-1"
            assert citation.score == 0.95
            assert citation.snippet == "变压器直流电阻资料二"
            assert citation.document_name == "a.docx"
            assert message.role == MessageRole.ASSISTANT

    _run(_check())


def test_stream_chat_falls_back_when_chunk_embeddings_are_missing(monkeypatch):
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.services import rag_service
    from app.db.session import session_scope

    calls = []

    async def fake_embed(texts):
        calls.append(list(texts))
        assert texts == ["变压器直流电阻"]
        return [[1.0, 0.0]]

    async def fake_rerank(query, documents):
        return [{"index": 0, "score": 0.9}]

    async def fake_stream_llm(messages, max_tokens=1024):
        yield "回答"

    monkeypatch.setattr(rag_service, "_embed", fake_embed)
    monkeypatch.setattr(rag_service, "_rerank", fake_rerank)
    monkeypatch.setattr(rag_service, "_stream_llm", fake_stream_llm)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers, "问答库")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    async def _seed():
        async with session_scope() as db:
            db.add(Document(
                id="doc-1",
                kb_id=kb_id,
                owner_id=user_id,
                filename="a.docx",
                parse_status=DocumentStatus.PARSED,
            ))
            db.add(DocumentChunk(
                id="chunk-1",
                document_id="doc-1",
                kb_id=kb_id,
                owner_id=user_id,
                chunk_index=0,
                content="变压器直流电阻资料",
                context_text="变压器直流电阻资料",
                is_parent=True,
                embedding=[],
            ))

    _run(_seed())

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        json={"content": "变压器直流电阻"},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert "回答" in body
    assert calls == [["变压器直流电阻"]]


def test_stream_chat_filters_invalid_rerank_indices(monkeypatch):
    from app.db.session import session_scope
    from app.models.chat import Citation
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.services import rag_service
    from sqlalchemy import select

    done_payload = None

    async def fake_embed(texts):
        assert texts == ["变压器直流电阻"]
        return [[1.0, 0.0]]

    async def fake_rerank(query, documents):
        assert documents == ["变压器直流电阻资料一", "变压器直流电阻资料二"]
        return [{"index": -1, "score": 0.99}, {"index": 2, "score": 0.98}, {"index": 0, "score": 0.5}]

    async def fake_stream_llm(messages, max_tokens=1024):
        yield "回答"

    monkeypatch.setattr(rag_service, "_embed", fake_embed)
    monkeypatch.setattr(rag_service, "_rerank", fake_rerank)
    monkeypatch.setattr(rag_service, "_stream_llm", fake_stream_llm)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers, "问答库")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    async def _seed():
        async with session_scope() as db:
            db.add(Document(
                id="doc-1",
                kb_id=kb_id,
                owner_id=user_id,
                filename="a.docx",
                parse_status=DocumentStatus.PARSED,
            ))
            db.add_all([
                DocumentChunk(
                    id="chunk-1",
                    document_id="doc-1",
                    kb_id=kb_id,
                    owner_id=user_id,
                    chunk_index=0,
                    content="变压器直流电阻资料一",
                    context_text="变压器直流电阻资料一",
                    is_parent=True,
                    embedding=[1.0, 0.0],
                ),
                DocumentChunk(
                    id="chunk-2",
                    document_id="doc-1",
                    kb_id=kb_id,
                    owner_id=user_id,
                    chunk_index=1,
                    content="变压器直流电阻资料二",
                    context_text="变压器直流电阻资料二",
                    is_parent=True,
                    embedding=[0.9, 0.1],
                ),
            ])

    _run(_seed())

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        json={"content": "变压器直流电阻"},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert "回答" in body

    async def _check():
        async with session_scope() as db:
            citations = list((await db.execute(select(Citation))).scalars().all())
            assert len(citations) == 1
            assert citations[0].score == 0.5
            assert citations[0].snippet == "变压器直流电阻资料一"

    _run(_check())


def test_stream_chat_persists_and_serializes_real_chunk_id(monkeypatch):
    from app.db.session import session_scope
    from app.models.chat import Citation
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.services import rag_service
    from sqlalchemy import select

    async def fake_embed(texts):
        return [[1.0, 0.0]]

    async def fake_rerank(query, documents):
        return [{"index": 0, "score": 0.95}]

    async def fake_stream_llm(messages, max_tokens=1024):
        yield "回答 [1]"

    monkeypatch.setattr(rag_service, "_embed", fake_embed)
    monkeypatch.setattr(rag_service, "_rerank", fake_rerank)
    monkeypatch.setattr(rag_service, "_stream_llm", fake_stream_llm)

    _run(reset_user_store())
    _run(reset_kb_store())
    _run(reset_doc_store())
    client = TestClient(app)
    headers = _auth_headers(client, "alice")
    kb_id = _create_kb(client, headers, "问答库")
    user_id = client.get("/api/v1/auth/me", headers=headers).json()["id"]
    session_id = client.post(
        "/api/v1/chat/sessions", json={"title": "测试", "kb_ids": [kb_id]}, headers=headers
    ).json()["id"]

    async def _seed():
        async with session_scope() as db:
            db.add(Document(
                id="doc-1",
                kb_id=kb_id,
                owner_id=user_id,
                filename="a.docx",
                parse_status=DocumentStatus.PARSED,
            ))
            db.add_all([
                DocumentChunk(
                    id="chunk-1",
                    document_id="doc-1",
                    kb_id=kb_id,
                    owner_id=user_id,
                    chunk_index=0,
                    content="资料一",
                    context_text="资料一",
                    is_parent=True,
                    embedding=[0.7, 0.3],
                ),
                DocumentChunk(
                    id="chunk-2",
                    document_id="doc-1",
                    kb_id=kb_id,
                    owner_id=user_id,
                    chunk_index=1,
                    content="资料二",
                    context_text="资料二",
                    is_parent=True,
                    embedding=[1.0, 0.0],
                ),
            ])

    _run(_seed())

    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages/stream",
        json={"content": "资料定位问题"},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert '"chunk_id": "chunk-2"' in body

    async def _check_db():
        async with session_scope() as db:
            citations = list((await db.execute(select(Citation))).scalars().all())
            assert len(citations) == 1
            assert citations[0].chunk_id == "chunk-2"

    _run(_check_db())

    messages = client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=headers).json()
    assistant = [m for m in messages if m["role"] in ("ASSISTANT", "assistant")][-1]
    citation = assistant["citations"][0]
    assert citation["chunk_id"] == "chunk-2"
    assert citation["chunkId"] == "chunk-2"


def test_legacy_rag_rerank_normalizes_dict_results():
    from app.services.rag_service import _normalize_rerank_results

    ranked = _normalize_rerank_results([{"index": "1", "score": "0.9"}], 2)

    assert ranked == [{"index": 1, "score": 0.9}]
