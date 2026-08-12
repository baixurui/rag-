# 引用高亮与多轮追问修复实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 实现引用来源分屏全文高亮，并修正多轮追问上下文重复/空消息风险。

**架构：** 后端在引用创建、流式完成事件和消息序列化中贯通真实 `chunk_id`；上下文构建排除本轮占位消息和空历史。前端复用文档 preview API，在 `CitationSplitPanel` 内拉取全文并高亮 snippet，同时让“引用来源”列表复用角标点击链路。

**技术栈：** FastAPI、SQLAlchemy、pytest、React、TypeScript、Vitest、Testing Library。

---

## 文件结构

- 修改：`backend/app/schemas/chat.py` — 扩展 citation 响应字段类型。
- 修改：`backend/app/api/v1/serializers.py` — 序列化真实 `chunk_id`。
- 修改：`backend/app/services/conversation_context.py` — 支持过滤消息和空内容。
- 修改：`backend/app/services/rag_context.py` — 传入排除消息 ID，避免上下文污染。
- 修改：`backend/app/services/rag_service.py` — 引用生成/保存/完成事件携带 `chunk_id`，构建上下文时排除当前占位消息。
- 修改：`backend/tests/test_chat.py` — 添加引用真实 chunk ID 回归测试。
- 修改：`backend/tests/test_chat_persistence_quality.py` — 添加上下文过滤回归测试。
- 修改：`frontend/src/types/chat.ts` — 扩展 citation 类型。
- 修改：`frontend/src/api/documents.ts` — 增加 preview API。
- 修改：`frontend/src/components/chat/CitationSplitPanel.tsx` — 加载全文、定位并高亮引用片段。
- 修改：`frontend/src/components/chat/MessageList.tsx` — 引用来源点击走分屏。
- 修改：`frontend/src/pages/ChatPage.tsx` — 映射 citation 新字段。
- 修改：`frontend/tests/chat.test.tsx` — 增加前端交互与高亮测试。

---

### 任务 1：后端贯通真实 chunk_id

**文件：**
- 修改：`backend/tests/test_chat.py`
- 修改：`backend/app/schemas/chat.py`
- 修改：`backend/app/api/v1/serializers.py`
- 修改：`backend/app/services/rag_service.py`

- [ ] **步骤 1：编写失败的测试**

在 `backend/tests/test_chat.py` 追加测试：

```python
def test_stream_chat_persists_and_serializes_real_chunk_id(monkeypatch):
    from app.db.session import session_scope
    from app.models.chat import Citation
    from app.models.document import Document, DocumentChunk, DocumentStatus
    from app.services import rag_service
    from sqlalchemy import select

    async def fake_embed(texts):
        return [[1.0, 0.0]]

    async def fake_rerank(query, documents):
        return [{"index": 1, "score": 0.95}]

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
        json={"content": "资料"},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())

    assert response.status_code == 200
    assert '"chunk_id":"chunk-2"' in body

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
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd backend && pytest tests/test_chat.py::test_stream_chat_persists_and_serializes_real_chunk_id -q`
预期：FAIL，断言 body 或序列化响应缺少真实 `chunk_id`。

- [ ] **步骤 3：编写最少实现代码**

在 `backend/app/schemas/chat.py` 修改 `CitationRead`：

```python
class CitationRead(BaseModel):
    id: int = 1
    source: str
    chunkId: str | int | None = None
    chunk_id: str | None = None
    text: str
    document_name: str | None = None
    document_id: str | None = None
    snippet: str | None = None
    score: float = 0.0
```

在 `backend/app/api/v1/serializers.py` 修改 `_serialize_citation`：

```python
def _serialize_citation(c: Citation) -> CitationRead:
    chunk_id = getattr(c, "chunk_id", None)
    return CitationRead(
        id=1,
        source=c.document_name,
        chunkId=chunk_id,
        chunk_id=chunk_id,
        text=c.snippet,
        document_name=c.document_name,
        document_id=c.document_id,
        snippet=c.snippet,
        score=c.score,
    )
```

在 `backend/app/services/rag_service.py` 的 citations append 中加入 `chunk_id`：

```python
citations.append({
    "document_id": chunk.document_id,
    "chunk_id": str(chunk.id),
    "document_name": chunk.document_id,
    "snippet": chunk.content[:800],
    "score": ranked_item["score"],
})
```

在保存 `Citation` 时加入字段：

```python
chunk_id=cite.get("chunk_id"),
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd backend && pytest tests/test_chat.py::test_stream_chat_persists_and_serializes_real_chunk_id -q`
预期：PASS。

---

### 任务 2：修正多轮上下文污染

**文件：**
- 修改：`backend/tests/test_chat_persistence_quality.py`
- 修改：`backend/app/services/conversation_context.py`
- 修改：`backend/app/services/rag_context.py`
- 修改：`backend/app/services/rag_service.py`

- [ ] **步骤 1：编写失败的测试**

在 `backend/tests/test_chat_persistence_quality.py` 追加测试：

```python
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
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd backend && pytest tests/test_chat_persistence_quality.py::test_build_rag_messages_excludes_current_and_empty_pending_messages -q`
预期：FAIL，`build_rag_messages` 不接受 `exclude_message_ids` 或包含空/重复消息。

- [ ] **步骤 3：编写最少实现代码**

在 `backend/app/services/conversation_context.py` 中让 `get_history` 接收排除集合，并跳过空内容：

```python
async def get_history(
    session_id: str,
    db: AsyncSession,
    limit: int = 10,
    exclude_message_ids: set[str] | None = None,
) -> list[dict[str, str]]:
    exclude_message_ids = exclude_message_ids or set()
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
    )
    rows = list(reversed(result.scalars().all()))
    messages = []
    for row in rows:
        if str(row.id) in exclude_message_ids:
            continue
        content = (row.content or "").strip()
        if not content:
            continue
        messages.append({
            "role": "assistant" if row.role == MessageRole.ASSISTANT else "user",
            "content": content,
        })
    return messages
```

在 `backend/app/services/rag_context.py` 修改签名并传递参数：

```python
async def build_rag_messages(
    session_id: str,
    query: str,
    chunks: list[dict],
    db: AsyncSession,
    exclude_message_ids: set[str] | None = None,
) -> list[dict[str, str]]:
    ...
    history = await get_history(session_id, db, exclude_message_ids=exclude_message_ids)
```

在 `backend/app/services/rag_service.py` 构建 messages 时传入：

```python
messages = await build_rag_messages(
    session_id,
    content,
    top_chunks,
    db,
    exclude_message_ids={user_msg_id, assistant_msg_id},
)
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd backend && pytest tests/test_chat_persistence_quality.py::test_build_rag_messages_excludes_current_and_empty_pending_messages -q`
预期：PASS。

---

### 任务 3：前端引用来源点击走分屏

**文件：**
- 修改：`frontend/tests/chat.test.tsx`
- 修改：`frontend/src/components/chat/MessageList.tsx`

- [ ] **步骤 1：编写失败的测试**

在 `frontend/tests/chat.test.tsx` 增加 import：

```typescript
import { MessageList } from '../src/components/chat/MessageList';
```

追加测试：

```typescript
it('opens split panel when clicking an inline citation source', () => {
  const citations = [{ document_name: 'a.docx', document_id: 'doc-1', snippet: '引用片段' }];
  const onCiteClick = vi.fn();

  render(
    <MessageList
      messages={[{
        id: 'assistant-1',
        role: 'ASSISTANT',
        content: '回答 [1]',
        citations,
      }]}
      onCiteClick={onCiteClick}
    />
  );

  fireEvent.click(screen.getByText('a.docx'));

  expect(onCiteClick).toHaveBeenCalledWith(1, citations);
});
```

如果文件当前未引入 `vi`，将 import 调整为：

```typescript
import { describe, expect, it, vi } from 'vitest';
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd frontend && npm test -- --run tests/chat.test.tsx -t "opens split panel when clicking an inline citation source"`
预期：FAIL，因为当前引用来源是普通 `<a>`，不会调用 `onCiteClick`。

- [ ] **步骤 3：编写最少实现代码**

在 `frontend/src/components/chat/MessageList.tsx` 将 citations inline 的 `<a>` 改为 `<button type="button">`：

```tsx
<button
  className="citation-item citation-link"
  key={i}
  type="button"
  onClick={() => handleCiteClick(i + 1, msg)}
  title="点击查看源文档段落"
>
  <strong>{c.document_name}</strong>
  <p>{c.snippet}</p>
</button>
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd frontend && npm test -- --run tests/chat.test.tsx -t "opens split panel when clicking an inline citation source"`
预期：PASS。

---

### 任务 4：前端分屏加载全文并高亮引用段落

**文件：**
- 修改：`frontend/tests/chat.test.tsx`
- 修改：`frontend/src/types/chat.ts`
- 修改：`frontend/src/api/documents.ts`
- 修改：`frontend/src/components/chat/CitationSplitPanel.tsx`
- 修改：`frontend/src/pages/ChatPage.tsx`

- [ ] **步骤 1：编写失败的测试**

在 `frontend/tests/chat.test.tsx` 增加 mock 和 import：

```typescript
import CitationSplitPanel from '../src/components/chat/CitationSplitPanel';
import * as documentsApi from '../src/api/documents';
```

追加测试：

```typescript
it('highlights the cited paragraph in document preview', async () => {
  vi.spyOn(documentsApi, 'getPreview').mockResolvedValue({
    id: 'doc-1',
    filename: 'a.docx',
    content: '前文\n引用片段需要高亮\n后文',
  } as any);

  render(
    <CitationSplitPanel
      citations={[{
        document_name: 'a.docx',
        document_id: 'doc-1',
        chunk_id: 'chunk-1',
        snippet: '引用片段需要高亮',
      }]}
      activeIndex={0}
      onClose={() => undefined}
      onSwitch={() => undefined}
    />
  );

  const highlighted = await screen.findByTestId('citation-highlight');
  expect(highlighted.textContent).toBe('引用片段需要高亮');
});
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd frontend && npm test -- --run tests/chat.test.tsx -t "highlights the cited paragraph"`
预期：FAIL，因为没有 `getPreview` 或没有高亮元素。

- [ ] **步骤 3：编写最少实现代码**

在 `frontend/src/types/chat.ts` 扩展类型：

```typescript
export interface Citation {
  document_name: string;
  document_id?: string | null;
  chunk_id?: string | null;
  chunkId?: string | number | null;
  snippet: string;
}
```

在 `frontend/src/api/documents.ts` 增加：

```typescript
export function getPreview(documentId: string): Promise<{ id: string; filename: string; content: string }> {
  return requestJson<{ id: string; filename: string; content: string }>(`/documents/${documentId}/preview`);
}
```

在 `frontend/src/pages/ChatPage.tsx` 的两处 citation map 中加入：

```typescript
chunk_id: c.chunk_id || c.chunkId || null,
chunkId: c.chunkId || c.chunk_id || null,
```

在 `frontend/src/components/chat/CitationSplitPanel.tsx` 用 `useEffect` 调用 `getPreview`，并按 snippet 分段渲染，匹配段落使用：

```tsx
<mark data-testid="citation-highlight" style={{ background: '#fef3c7', padding: '2px 4px', borderRadius: 4 }}>
  {match}
</mark>
```

- [ ] **步骤 4：运行测试验证通过**

运行：`cd frontend && npm test -- --run tests/chat.test.tsx -t "highlights the cited paragraph"`
预期：PASS。

---

### 任务 5：回归验证

**文件：**
- 验证：`backend/tests/test_chat.py`
- 验证：`backend/tests/test_chat_persistence_quality.py`
- 验证：`frontend/tests/chat.test.tsx`

- [ ] **步骤 1：运行后端目标测试**

运行：`cd backend && pytest tests/test_chat.py tests/test_chat_persistence_quality.py -q`
预期：PASS。

- [ ] **步骤 2：运行前端目标测试**

运行：`cd frontend && npm test -- --run tests/chat.test.tsx`
预期：PASS。

- [ ] **步骤 3：运行构建验证**

运行：`cd frontend && npm run build`
预期：PASS，无 TypeScript 构建错误。

- [ ] **步骤 4：记录结果**

在最终回复中列出实际执行的验证命令和结果；若有失败，记录失败输出与未完成项。
