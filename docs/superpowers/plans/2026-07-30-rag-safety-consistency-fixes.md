# RAG 安全与一致性修复实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 在不改变用户可见功能和 API 契约的前提下，修复 RAG 项目的权限、向量索引一致性、错误可观测性和配置一致性问题。

**架构：** 采用小步 TDD 修复。权限逻辑优先复用现有服务；向量库在边界处做 schema 校验；文档处理失败状态使用现有状态模型表达，避免新增接口契约。

**技术栈：** FastAPI、SQLAlchemy、pytest、Qdrant client、Pydantic Settings、React/Vitest。

---

## 文件结构

- 修改：`backend/app/services/document_service.py` — 文档上传权限、embedding/Qdrant 失败状态与日志。
- 修改：`backend/app/vector_stores/qdrant_store.py` — Qdrant collection schema 校验。
- 修改：`backend/app/retrievers/vector_retriever.py` — cosine 维度保护和 Qdrant fallback 日志。
- 修改：`backend/app/main.py` — Redis 健康检查 URL 脱敏。
- 修改：`backend/app/services/rag_service.py` — 会话创建时校验 `kb_ids`。
- 修改：`backend/app/services/rag_service.py` — RAG 上下文条数改用 `rerank_top_k`。
- 修改：`backend/app/services/knowledge_base_service.py` — 统一 `SUPER_ADMIN`、`ADMIN`、`KbAdmin` 权限语义。
- 修改：`backend/pyproject.toml` — Python 版本声明调整为 3.12。
- 修改：`.env.example` — 开发端口与启动脚本统一。
- 测试：`backend/tests/test_documents.py`、`backend/tests/test_permissions.py`、`backend/tests/test_health_dependencies.py`、`backend/tests/test_chat.py`、`backend/tests/test_retriever_consistency.py`、`backend/tests/test_qdrant_store.py`。

## 任务 1：文档上传写权限

**文件：**
- 修改：`backend/app/services/document_service.py:104-113`
- 测试：`backend/tests/test_permissions.py`

- [ ] **步骤 1：编写失败测试**

在 `backend/tests/test_permissions.py` 添加测试：普通用户不能向他人知识库上传文档。测试使用现有 client fixture、登录 helper 和知识库创建 helper；如果文件中已有类似 helper，复用现有命名。

```python
async def test_user_cannot_upload_to_another_users_kb(client):
    owner_token = await _login(client, "owner-upload", "owner@example.com")
    other_token = await _login(client, "other-upload", "other@example.com")

    kb_resp = await client.post(
        "/api/v1/knowledge-bases",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": "Owner KB", "description": "", "scenarios": []},
    )
    assert kb_resp.status_code == 201
    kb_id = kb_resp.json()["id"]

    resp = await client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers={"Authorization": f"Bearer {other_token}"},
        files={"files": ("demo.txt", b"hello", "text/plain")},
    )

    assert resp.status_code == 403
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_permissions.py::test_user_cannot_upload_to_another_users_kb -q`

预期：FAIL，当前实现返回 201 或 200。

- [ ] **步骤 3：最小实现**

在 `create_docs()` 开头复用 `get_kb(kb_id, user)`，替代只查存在不查权限的逻辑。保留后续 `kb.document_count` 更新所需的 DB row。

```python
async def create_docs(kb_id: str, files: list[UploadFile], user: User) -> list[Document]:
    await get_kb(kb_id, user)
    import_models()
    storage_dir = Path(get_settings().file_storage_dir)
    storage_dir.mkdir(parents=True, exist_ok=True)
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_permissions.py::test_user_cannot_upload_to_another_users_kb -q`

预期：PASS。

## 任务 2：会话 `kb_ids` 访问校验

**文件：**
- 修改：`backend/app/services/rag_service.py:39-47`
- 测试：`backend/tests/test_chat.py`

- [ ] **步骤 1：编写失败测试**

在 `backend/tests/test_chat.py` 添加测试：普通用户不能创建绑定他人知识库的会话。

```python
async def test_user_cannot_create_session_with_inaccessible_kb(client):
    owner_token = await _login(client, "session-owner", "session-owner@example.com")
    other_token = await _login(client, "session-other", "session-other@example.com")

    kb_resp = await client.post(
        "/api/v1/knowledge-bases",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"name": "Private KB", "description": "", "scenarios": []},
    )
    assert kb_resp.status_code == 201

    resp = await client.post(
        "/api/v1/chat/sessions",
        headers={"Authorization": f"Bearer {other_token}"},
        json={"title": "test", "kb_ids": [kb_resp.json()["id"]]},
    )

    assert resp.status_code == 403
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_chat.py::test_user_cannot_create_session_with_inaccessible_kb -q`

预期：FAIL，当前实现允许创建。

- [ ] **步骤 3：最小实现**

在 `create_session()` 创建 DB row 之前逐个调用 `get_kb()`。

```python
from app.services.knowledge_base_service import get_kb

async def create_session(payload: ChatSessionCreate, user: User) -> ChatSession:
    import_models()
    for kb_id in payload.kb_ids or []:
        await get_kb(kb_id, user)
    async with session_scope() as db:
        item = ChatSession(...)
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_chat.py::test_user_cannot_create_session_with_inaccessible_kb -q`

预期：PASS。

## 任务 3：知识库权限语义统一

**文件：**
- 修改：`backend/app/services/knowledge_base_service.py:23-27`
- 测试：`backend/tests/test_permissions.py`

- [ ] **步骤 1：编写失败测试**

添加测试：`SUPER_ADMIN` 可以读取普通用户知识库；授权 `KbAdmin` 可以读取被授权知识库。若现有测试已有角色创建 helper，复用它。

```python
async def test_super_admin_can_access_any_kb(client):
    user_token = await _login(client, "kb-owner", "kb-owner@example.com")
    admin_token = await _login_super_admin(client)

    kb_resp = await client.post(
        "/api/v1/knowledge-bases",
        headers={"Authorization": f"Bearer {user_token}"},
        json={"name": "User KB", "description": "", "scenarios": []},
    )
    assert kb_resp.status_code == 201

    resp = await client.get(
        f"/api/v1/knowledge-bases/{kb_resp.json()['id']}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )

    assert resp.status_code == 200
```

- [ ] **步骤 2：运行测试验证失败或确认缺口**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_permissions.py::test_super_admin_can_access_any_kb -q`

预期：当前实现可能 FAIL，因为只认 `ADMIN`。

- [ ] **步骤 3：最小实现**

将 `_check_access()` 改为支持 `SUPER_ADMIN` 与 `ADMIN`。如果函数需要 DB 才能检查 `KbAdmin`，新增 async helper `_check_access(db, user, kb)` 并更新调用点。

```python
async def _check_access(db, user: User, kb: KnowledgeBase) -> None:
    if user.role in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
        return
    result = await db.execute(
        select(KbAdmin).where(KbAdmin.user_id == user.id, KbAdmin.kb_id == kb.id)
    )
    if result.scalar():
        return
    if str(kb.owner_id) != str(user.id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问该知识库")
```

- [ ] **步骤 4：运行相关权限测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_permissions.py tests/test_knowledge_bases.py -q`

预期：PASS。

## 任务 4：Qdrant collection schema 校验

**文件：**
- 修改：`backend/app/vector_stores/qdrant_store.py:149-155`
- 测试：`backend/tests/test_qdrant_store.py`

- [ ] **步骤 1：编写失败测试**

创建或更新 `backend/tests/test_qdrant_store.py`，用 fake client 模拟 collection 已存在但维度不匹配。

```python
import pytest

from app.vector_stores.qdrant_store import QdrantStore

class _VectorConfig:
    size = 1024
    distance = "Cosine"

class _CollectionInfo:
    class config:
        class params:
            vectors = _VectorConfig()

class _FakeClient:
    def collection_exists(self, collection_name):
        return True

    def get_collection(self, collection_name):
        return _CollectionInfo()


def test_qdrant_existing_collection_vector_size_mismatch_raises(monkeypatch):
    store = object.__new__(QdrantStore)
    store._client = _FakeClient()
    store._collection = "rag_chunks"

    with pytest.raises(RuntimeError, match="vector size"):
        store._ensure_collection(768)
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_qdrant_store.py::test_qdrant_existing_collection_vector_size_mismatch_raises -q`

预期：FAIL，当前 `_ensure_collection()` 直接 return。

- [ ] **步骤 3：最小实现**

在 collection 存在时读取 collection info，并兼容 Qdrant 的 single vector config。

```python
def _ensure_collection(self, vector_size: int) -> None:
    if self._client.collection_exists(self._collection):
        info = self._client.get_collection(self._collection)
        vectors = info.config.params.vectors
        actual_size = getattr(vectors, "size", None)
        actual_distance = str(getattr(vectors, "distance", "")).lower()
        if actual_size != vector_size:
            raise RuntimeError(
                f"Qdrant collection vector size mismatch: expected {vector_size}, got {actual_size}"
            )
        if actual_distance and "cosine" not in actual_distance:
            raise RuntimeError(
                f"Qdrant collection distance mismatch: expected Cosine, got {actual_distance}"
            )
        return
    self._client.create_collection(...)
```

- [ ] **步骤 4：运行 Qdrant store 测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_qdrant_store.py -q`

预期：PASS。

## 任务 5：embedding/Qdrant 失败状态准确

**文件：**
- 修改：`backend/app/services/document_service.py:232-294`
- 测试：`backend/tests/test_documents.py`

- [ ] **步骤 1：编写失败测试**

添加测试：embedding 失败后文档状态不是 `PARSED`，错误信息包含索引失败。

```python
async def test_process_doc_marks_failed_when_embedding_fails(client, monkeypatch):
    token = await _login(client, "embed-fail", "embed-fail@example.com")
    kb_id = await _create_kb(client, token, "Embedding Fail KB")
    doc_id = await _upload_text_doc(client, token, kb_id, "hello world")

    async def fail_embed(texts):
        raise RuntimeError("embedding unavailable")

    monkeypatch.setattr("app.services.document_service._embed_texts", fail_embed)

    resp = await client.post(
        f"/api/v1/documents/{doc_id}/process",
        headers={"Authorization": f"Bearer {token}"},
        json={},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["parse_status"] == "failed"
    assert "索引失败" in body["parse_error"]
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_documents.py::test_process_doc_marks_failed_when_embedding_fails -q`

预期：FAIL，当前状态为 parsed。

- [ ] **步骤 3：最小实现**

引入 `index_error` 变量。解析和分块成功但 embedding 或 Qdrant 失败时，保存 parsed 文件和 chunks，但最终状态设为 `FAILED`，错误信息写入 `parse_error`。

```python
index_error = ""
try:
    vectors = await _embed_texts([...])
    if len(vectors) != len(child_candidates):
        index_error = f"索引失败: embedding 数量不匹配，expected={len(child_candidates)}, got={len(vectors)}"
    else:
        child_embeddings = {...}
except Exception as exc:
    index_error = f"索引失败: {type(exc).__name__}: {exc}"

...
if vector_store is not None and vector_chunks:
    try:
        vector_store.remove_document(str(doc.id))
        vector_store.upsert(vector_chunks)
    except Exception as exc:
        index_error = f"索引失败: {type(exc).__name__}: {exc}"

if index_error:
    doc.parse_status = DocumentStatus.FAILED
    doc.parse_error = index_error
else:
    doc.parse_status = DocumentStatus.PARSED
    doc.parse_error = ""
```

- [ ] **步骤 4：运行文档测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_documents.py tests/test_document_persistence.py -q`

预期：PASS。

## 任务 6：Redis 健康检查脱敏

**文件：**
- 修改：`backend/app/main.py:43-54`
- 测试：`backend/tests/test_health_dependencies.py`

- [ ] **步骤 1：编写失败测试**

添加纯函数或接口测试，确保 password 不出现在健康检查返回中。

```python
from app.main import _mask_url


def test_mask_url_hides_redis_password():
    masked = _mask_url("redis://user:secret@example.com:6379/0")

    assert "secret" not in masked
    assert "***" in masked
    assert "example.com" in masked
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_health_dependencies.py::test_mask_url_hides_redis_password -q`

预期：FAIL，`_mask_url` 不存在。

- [ ] **步骤 3：最小实现**

在 `main.py` 新增 `_mask_url()`，并在 `_check_redis()` 成功返回中使用。

```python
from urllib.parse import urlsplit, urlunsplit


def _mask_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.password:
        return url
    username = parts.username or ""
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    auth = f"{username}:***@" if username else "***@"
    return urlunsplit((parts.scheme, f"{auth}{host}{port}", parts.path, parts.query, parts.fragment))
```

- [ ] **步骤 4：运行健康检查测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_health_dependencies.py -q`

预期：PASS。

## 任务 7：检索维度保护和 fallback 日志

**文件：**
- 修改：`backend/app/retrievers/vector_retriever.py:1-16`、`backend/app/retrievers/vector_retriever.py:35-44`
- 测试：`backend/tests/test_retriever_consistency.py`

- [ ] **步骤 1：编写失败测试**

创建 `backend/tests/test_retriever_consistency.py`。

```python
from app.retrievers.vector_retriever import _cosine


def test_cosine_dimension_mismatch_returns_zero():
    assert _cosine([1.0, 2.0, 3.0], [1.0]) == 0.0
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_retriever_consistency.py::test_cosine_dimension_mismatch_returns_zero -q`

预期：FAIL，当前返回基于截断向量的分数。

- [ ] **步骤 3：最小实现**

```python
import logging

logger = logging.getLogger(__name__)


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        logger.warning("Embedding dimension mismatch: query=%s chunk=%s", len(a), len(b))
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    ...
```

在 Qdrant fallback 处记录异常：

```python
except Exception:
    logger.exception("Qdrant search failed; falling back to database embeddings")
    child_hits = []
```

- [ ] **步骤 4：运行检索测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_retriever_consistency.py -q`

预期：PASS。

## 任务 8：RAG 上下文条数配置化

**文件：**
- 修改：`backend/app/services/rag_service.py:135-149`
- 测试：`backend/tests/test_chat.py`

- [ ] **步骤 1：编写失败测试**

添加测试：当 `rerank_top_k=3` 且检索返回 3 条时，构建上下文包含 3 条引用。

```python
async def test_build_context_uses_rerank_top_k(monkeypatch, user_factory):
    from app.retrievers.base import RetrievedChunk
    from app.services import rag_service

    class _Retriever:
        async def retrieve(self, content, kb_ids, owner_id=None):
            return [
                RetrievedChunk(document_id=f"doc-{i}", chunk_id=f"chunk-{i}", content=f"content-{i}", context_text=f"ctx-{i}", score=1.0)
                for i in range(3)
            ]

    monkeypatch.setattr(rag_service, "_get_retriever", lambda: _Retriever())
    monkeypatch.setattr(rag_service.get_settings(), "rerank_top_k", 3)
    session = type("Session", (), {"kb_ids": ["kb-1"]})()
    user = user_factory(id="user-1")

    context, citations = await rag_service._build_context(session, "查询内容足够长", user)

    assert len(context) == 3
    assert len(citations) == 3
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_chat.py::test_build_context_uses_rerank_top_k -q`

预期：FAIL，当前只返回 2 条。

- [ ] **步骤 3：最小实现**

```python
limit = max(get_settings().rerank_top_k, 0)
for chunk in chunks[:limit]:
    ...
```

- [ ] **步骤 4：运行聊天测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_chat.py -q`

预期：PASS。

## 任务 9：配置一致性

**文件：**
- 修改：`backend/pyproject.toml:5`
- 修改：`.env.example:5-7`
- 测试：`backend/tests/test_autodl_config.py`

- [ ] **步骤 1：编写失败测试**

在 `backend/tests/test_autodl_config.py` 添加测试：`requires-python` 包含 3.12；`.env.example` 默认后端端口为 8010，前端 API 指向 8010。

```python
from pathlib import Path


def test_python_and_dev_port_examples_are_consistent():
    root = Path(__file__).resolve().parents[2]
    pyproject = (root / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    env_example = (root / ".env.example").read_text(encoding="utf-8")

    assert 'requires-python = ">=3.12"' in pyproject
    assert "BACKEND_PORT=8010" in env_example
    assert "FRONTEND_API_BASE_URL=http://localhost:8010/api/v1" in env_example
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_autodl_config.py::test_python_and_dev_port_examples_are_consistent -q`

预期：FAIL，当前为 `>=3.11` 和端口 8000。

- [ ] **步骤 3：最小实现**

将 `backend/pyproject.toml` 改为：

```toml
requires-python = ">=3.12"
```

将 `.env.example` 改为：

```env
BACKEND_PORT=8010
FRONTEND_API_BASE_URL=http://localhost:8010/api/v1
```

- [ ] **步骤 4：运行配置测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest tests/test_autodl_config.py -q`

预期：PASS。

## 任务 10：完整验证

**文件：**
- 涉及全部已修改文件。

- [ ] **步骤 1：运行后端完整测试**

运行：`cd /root/autodl-tmp/my-rag/backend && python -m pytest -q`

预期：全部 PASS。

- [ ] **步骤 2：运行前端测试与构建**

运行：`cd /root/autodl-tmp/my-rag/frontend && npm test -- --run && npm run build`

预期：测试全部 PASS，构建成功。

- [ ] **步骤 3：检查变更范围**

运行：`cd /root/autodl-tmp/my-rag && git diff -- backend/app backend/tests backend/pyproject.toml .env.example docs/superpowers`

预期：只包含本计划列出的修复和测试。若当前目录不是 git 仓库，改用 `find` 和文件阅读抽查。

## 自检结果

- 规格覆盖：权限、Qdrant schema、索引失败、Redis 脱敏、检索维度、上下文条数、配置一致性均有任务覆盖。
- 占位符扫描：无“待定”“TODO”“类似任务”等占位表达。
- 类型一致性：所有函数名、文件路径来自现有代码或本计划明确定义。
- 范围控制：未纳入异步 Qdrant、队列、TLS/API key、前端交互变更。
