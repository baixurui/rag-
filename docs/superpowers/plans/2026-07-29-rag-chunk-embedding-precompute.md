# RAG Chunk Embedding 预计算 实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 文档入库时预计算 parent chunk embedding 并保存到 SQLite，问答时只计算问题 embedding，复用已保存的 chunk embedding，消除每次问答重新向量化候选文档的 30–60 秒瓶颈。

**架构：** 在 `DocumentChunk` 增加 JSON 字段 `embedding`，入库/重建索引时为 parent chunk 批量写入向量。`rag_service.stream_chat()` 保留关键词预筛选和 reranker，但把候选 chunk 排序改成复用 `chunk.embedding`；历史 chunk 没有 embedding 时走关键词回退，不阻断问答。

**技术栈：** FastAPI、SQLAlchemy 2、Alembic、SQLite JSON、pytest、httpx。

---

## 将要修改的文件

- 修改：`backend/app/models/document.py`
  - `DocumentChunk` 新增 `embedding` JSON 字段，默认空数组。
- 创建：`backend/alembic/versions/20260729_0008_add_chunk_embedding.py`
  - 为 `document_chunks` 增加 `embedding` JSON 列，默认 `[]`。
- 修改：`backend/app/services/document_service.py`
  - 增加内部 `_embed_texts()` helper。
  - `process_doc()` 创建 chunks 前，为 parent chunks 批量生成 embedding。
  - embedding 服务失败时不让文档解析失败，embedding 写空数组。
- 修改：`backend/app/services/rag_service.py`
  - 删除问答时对 `cand_texts` 的实时 `_embed()` 调用。
  - 只计算用户问题 embedding，并对已有 `DocumentChunk.embedding` 做 cosine 排序。
  - 没有可用 chunk embedding 时回退到关键词候选。
- 修改：`backend/tests/test_documents.py`
  - 覆盖 `process_doc()` 会把 parent chunk embedding 保存到数据库。
- 修改：`backend/tests/test_chat.py`
  - 覆盖 `stream_chat()` 不再对候选 chunk 文本调用 embedding，只对问题调用一次 embedding。
  - 覆盖没有 chunk embedding 时仍可 fallback 输出 SSE。

## 任务 1：数据模型和迁移

**文件：**
- 修改：`backend/app/models/document.py`
- 创建：`backend/alembic/versions/20260729_0008_add_chunk_embedding.py`
- 测试：`backend/tests/test_documents.py`

- [ ] **步骤 1：编写失败的模型测试**

在 `backend/tests/test_documents.py` 增加：

```python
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py::test_document_chunk_has_embedding_default -q`
预期：FAIL，报错包含 `AttributeError` 或断言找不到 `embedding` 属性。

- [ ] **步骤 3：实现模型字段**

在 `backend/app/models/document.py` 的 import 保持已有 `JSON`，在 `DocumentChunk` 中 `score` 后增加：

```python
    embedding: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
```

- [ ] **步骤 4：创建 Alembic 迁移**

创建 `backend/alembic/versions/20260729_0008_add_chunk_embedding.py`：

```python
"""add chunk embedding column

Revision ID: 20260729_0008
Revises: 20260728_0007
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20260729_0008"
down_revision: str | None = "20260728_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("document_chunks", sa.Column("embedding", sa.JSON(), server_default="[]", nullable=False))


def downgrade() -> None:
    op.drop_column("document_chunks", "embedding")
```

- [ ] **步骤 5：运行测试验证通过**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py::test_document_chunk_has_embedding_default -q`
预期：PASS。

## 任务 2：入库时预计算 parent chunk embedding

**文件：**
- 修改：`backend/app/services/document_service.py`
- 修改：`backend/tests/test_documents.py`

- [ ] **步骤 1：编写失败的入库测试**

在 `backend/tests/test_documents.py` 增加：

```python
def test_process_doc_saves_parent_chunk_embeddings(monkeypatch):
    from app.models.document import DocumentChunk
    from app.services import document_service

    async def fake_embed_texts(texts):
        return [[float(index + 1), float(len(text))] for index, text in enumerate(texts)]

    monkeypatch.setattr(document_service, "_embed_texts", fake_embed_texts)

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

    assert upload.status_code == 201
    doc_id = upload.json()["id"]

    async def _load_parent_embeddings():
        from app.db.session import session_scope
        from sqlalchemy import select
        async with session_scope() as db:
            result = await db.execute(
                select(DocumentChunk).where(DocumentChunk.document_id == doc_id, DocumentChunk.is_parent == True)
            )
            return [chunk.embedding for chunk in result.scalars().all()]

    embeddings = _run(_load_parent_embeddings())
    assert embeddings
    assert all(embedding for embedding in embeddings)
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py::test_process_doc_saves_parent_chunk_embeddings -q`
预期：FAIL，因为 `_embed_texts` 尚不存在或 parent chunks 未写入 embedding。

- [ ] **步骤 3：增加 `_embed_texts()` helper**

在 `backend/app/services/document_service.py` imports 中加入 `httpx`，并在 `_guess_type()` 后加入：

```python
async def _embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    settings = get_settings()
    payload = {"model": settings.vllm_embedding_model, "input": texts}
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(f"{settings.vllm_embedding_base_url}/v1/embeddings", json=payload)
        response.raise_for_status()
        data = response.json()
        return [item["embedding"] for item in data["data"]]
```

- [ ] **步骤 4：在 `process_doc()` 中批量生成 parent embeddings**

在删除旧 chunks 后、循环 `for c in candidates:` 前增加：

```python
            parent_candidates = [c for c in candidates if getattr(c, "is_parent", False)]
            parent_embeddings: dict[int, list[float]] = {}
            try:
                vectors = await _embed_texts([(c.context_text or c.content) for c in parent_candidates])
                parent_embeddings = {id(c): vectors[index] for index, c in enumerate(parent_candidates)}
            except Exception:
                parent_embeddings = {}
```

创建 `DocumentChunk` 时增加参数：

```python
                        embedding=parent_embeddings.get(id(c), []),
```

- [ ] **步骤 5：运行测试验证通过**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py::test_process_doc_saves_parent_chunk_embeddings -q`
预期：PASS。

- [ ] **步骤 6：验证 embedding 服务失败不阻断解析**

在 `backend/tests/test_documents.py` 增加：

```python
def test_process_doc_keeps_chunks_when_embedding_service_fails(monkeypatch):
    from app.models.document import DocumentChunk
    from app.services import document_service

    async def fail_embed_texts(texts):
        raise RuntimeError("embedding unavailable")

    monkeypatch.setattr(document_service, "_embed_texts", fail_embed_texts)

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

    assert upload.status_code == 201
    assert upload.json()["parse_status"] == "PARSED"
    doc_id = upload.json()["id"]

    async def _load_embeddings():
        from app.db.session import session_scope
        from sqlalchemy import select
        async with session_scope() as db:
            result = await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
            return [chunk.embedding for chunk in result.scalars().all()]

    assert _run(_load_embeddings())
    assert all(embedding == [] for embedding in _run(_load_embeddings()))
```

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py::test_process_doc_keeps_chunks_when_embedding_service_fails -q`
预期：PASS。

## 任务 3：问答时复用已保存 embedding

**文件：**
- 修改：`backend/app/services/rag_service.py`
- 修改：`backend/tests/test_chat.py`

- [ ] **步骤 1：编写失败测试：候选文本不再被 embedding**

在 `backend/tests/test_chat.py` 增加：

```python
def test_stream_chat_embeds_only_query_when_chunk_embeddings_exist(monkeypatch):
    from app.models.chat import ChatSession
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.models.user import User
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_chat.py::test_stream_chat_embeds_only_query_when_chunk_embeddings_exist -q`
预期：FAIL，因为当前 `stream_chat()` 会对候选文本再次调用 `_embed(cand_texts)`。

- [ ] **步骤 3：修改排序逻辑复用 `chunk.embedding`**

在 `backend/app/services/rag_service.py` 中替换当前这段逻辑：

```python
                query_vecs = await _embed([content])
                query_vec = query_vecs[0]
                cand_texts = [c.content for c in candidates]
                cand_vecs = await _embed(cand_texts)
```

改成：

```python
                query_vecs = await _embed([content])
                query_vec = query_vecs[0]
                embedded_candidates = [(c, c.embedding) for c in candidates if getattr(c, "embedding", None)]
                if not embedded_candidates:
                    parent_chunks = candidates[:retrieval_top]
                    raise RuntimeError("no precomputed chunk embeddings")
```

并把 `scored2` 构建改为：

```python
                scored2 = [(c, _cosine(query_vec, vector)) for c, vector in embedded_candidates]
                scored2.sort(key=lambda x: x[1], reverse=True)
                parent_chunks = [c for c, _ in scored2[:retrieval_top]]
```

保留外层 `except Exception: parent_chunks = candidates[:retrieval_top]`，用于历史数据回退。

- [ ] **步骤 4：运行测试验证通过**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_chat.py::test_stream_chat_embeds_only_query_when_chunk_embeddings_exist -q`
预期：PASS。

- [ ] **步骤 5：编写 fallback 测试**

在 `backend/tests/test_chat.py` 增加一个测试，构造 parent chunk 的 `embedding=[]`，mock `_embed` 只允许 `[query]`，mock `_stream_llm` 返回 `回答`，确认 SSE 仍包含 `回答`。

测试函数名：`test_stream_chat_falls_back_when_chunk_embeddings_are_missing`
运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_chat.py::test_stream_chat_falls_back_when_chunk_embeddings_are_missing -q`
预期：PASS。

## 任务 4：集成验证和性能复测

**文件：**
- 仅执行验证命令，不修改文件。

- [ ] **步骤 1：运行后端聚焦测试**

运行：`cd /root/autodl-tmp/my-rag/backend && pytest tests/test_documents.py tests/test_chat.py -q`
预期：PASS。

- [ ] **步骤 2：运行数据库初始化检查**

运行：`cd /root/autodl-tmp/my-rag/backend && python -c "from app.db.session import ensure_tables; import asyncio; asyncio.run(ensure_tables())"`
预期：退出码 0。

- [ ] **步骤 3：真实服务性能复测**

在服务重启并有新入库文档后，复用已登录账号调用 `/api/v1/chat/sessions/{session_id}/stream`，记录：
- `analyzing` 到 `reranking` 耗时。
- `generating` 首字耗时。
- 总耗时。

预期：不再出现每次候选 chunk embedding 的 30–60 秒耗时；首字延迟相比当前约 40 秒明显下降。

## 注意事项

- 当前项目不是 git 仓库，执行者不要 commit；报告说明无法 commit 即可。
- 如果现有 SQLite 数据库已有 `document_chunks` 表，`ensure_tables()` 不会给旧表添加新列；真实环境需要运行 Alembic 或手动执行迁移。
- 历史 chunk 没有 embedding 不应导致问答失败。
- 不要在本计划里接入 Qdrant。
