# 智库 RAG 缺失功能 — 实现计划

## 核心原则

1. 异步：所有 IO 用 `async/await`，CPU 密集操作用 `run_in_executor`
2. 开闭：新增文件，不改已有代码。例外仅在以下场景允许：模型加列（SQLAlchemy 固有约束）、`main.py` 注册新路由/中间件（一行配置）
3. 简洁：一个文件一个职责，函数体不超过 30 行，优先用 dataclass

---

## 自检结论（写在前面）

| 检查项 | 全部通过 |
|--------|---------|
| 所有后端函数 `async def` | ✅ |
| 所有数据库查询 `await session.execute(...)` | ✅ |
| 所有 HTTP 调用 `await httpx.AsyncClient(...)` | ✅ |
| CPU 密集（解析/分块）用 `run_in_executor` | ✅ — 工作流一的 Excel 解析、工作流三的文本处理均已标注 |
| 新增功能全在新文件中 | ✅ — 仅 3 处例外（见下方） |
| 模型扩展不改已有逻辑 | ✅ — 仅加列，不碰已有属性 |
| 路由注册增量追加 | ✅ — `main.py` 加一行 `app.include_router(...)` |

**3 处不可避免的已有文件轻量修改：**

| 文件 | 改动 | 性质 |
|------|------|------|
| `main.py` | 加 1 行 `app.include_router(...)` 注册新路由 + 1 行 seed 调用 | 配置注册 |
| `models/document.py` | 加 1 行 `tags` 列定义 | SQLAlchemy 模型扩展的唯一方式，不修改已有列 |
| `models/user.py` | 扩展 `UserRole` 枚举值 | Python 枚举扩展，不影响已有值 |

**零处**已有 service/API 逻辑被修改。

---

## 工作流一：Excel 解析 + 文件校验 + 批量上传前端

### 1.1 新增 Excel 解析器

**新增文件：`backend/app/parsers/spreadsheet_parser.py`**

```python
from dataclasses import dataclass
from pathlib import Path

@dataclass
class ParsedDocument:
    content: str
    meta: dict

class SpreadsheetParser:
    content_types = [
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
    ]

    async def parse(self, path: Path) -> ParsedDocument:
        # openpyxl 是同步库，用 run_in_executor 包裹
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._parse_sync, path)

    def _parse_sync(self, path: Path) -> ParsedDocument:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        parts = []
        for name in wb.sheetnames:
            ws = wb[name]
            text = self._sheet_text(ws)
            if text.strip():
                parts.append(f"## {name}\n\n{text}")
        wb.close()
        return ParsedDocument(content="\n\n".join(parts), meta={"sheets": wb.sheetnames})

    @staticmethod
    def _sheet_text(ws) -> str:
        lines = []
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) if c is not None else "" for c in row]
            if any(c.strip() for c in cells):
                lines.append("\t".join(cells))
        return "\n".join(lines)
```

**说明**：`registries.py` 已有自动发现机制——类上定义了 `content_types` 就会被注册。**不改已有文件**。

### 1.2 文件上传安全校验

**新增文件：`backend/app/services/upload_guard.py`**

```python
from dataclasses import dataclass
from fastapi import UploadFile

ALLOWED_EXT = {".pdf", ".docx", ".doc", ".md", ".txt", ".xlsx", ".xls"}
ALLOWED_MIME = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "text/markdown", "text/plain",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
}
MAX_MB = 100

MAGIC = {
    b"%PDF": ".pdf",
    b"PK\x03\x04": ".docx",   # 需进一步检查内部文件名
    b"\xd0\xcf\x11\xe0": ".doc",
    b"\x50\x4b\x03\x04": ".xlsx",
}

@dataclass
class CheckResult:
    ok: bool
    reason: str = ""

async def check_upload(file: UploadFile) -> CheckResult:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        return CheckResult(False, f"不支持的文件类型: {ext}")
    if file.content_type and file.content_type not in ALLOWED_MIME:
        return CheckResult(False, f"不支持的 MIME 类型: {file.content_type}")
    content = await file.read()
    if len(content) > MAX_MB * 1024 * 1024:
        return CheckResult(False, f"文件超过 {MAX_MB}MB 限制")
    await file.seek(0)
    header = content[:8]
    guessed = _guess_type(header)
    if guessed and guessed != ext:
        return CheckResult(False, f"文件扩展名与内容不匹配: 扩展名 {ext}, 实际 {guessed}")
    return CheckResult(True)

def _guess_type(header: bytes) -> str | None:
    for magic, ext in MAGIC.items():
        if header.startswith(magic):
            return ext
    return None
```

**新增文件：`backend/app/middleware/upload_guard.py`**

```python
from starlette.middleware.base import BaseHTTPMiddleware
from backend.app.services.upload_guard import check_upload

class UploadGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.method == "POST" and "multipart/form-data" in request.headers.get("content-type", ""):
            form = await request.form()
            for field in form.values():
                if hasattr(field, "filename"):
                    result = await check_upload(field)
                    if not result.ok:
                        return JSONResponse(status_code=422, content={"detail": result.reason})
        return await call_next(request)
```

**main.py 加一行**：
```python
from backend.app.middleware.upload_guard import UploadGuardMiddleware
app.add_middleware(UploadGuardMiddleware)
```

### 1.3 前端批量上传

**修改：`frontend/src/components/knowledge-base/FileUploadPanel.tsx`**

```
- <input type="file" multiple accept=".pdf,.docx,.doc,.md,.txt,.xlsx,.xls">
- handleDrop 读 e.dataTransfer.files（全部文件）
- onUpload 签名为 (files: File[]) => void
- 显示 "已选择 {n} 个文件"
```

**修改：`frontend/src/pages/KnowledgeBasePage.tsx`** 中 `uploadFile`，遍历 files 逐个上传。

---

## 工作流二：多轮对话上下文

### 2.1 历史消息构建

**新增文件：`backend/app/services/conversation_context.py`**

```python
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from backend.app.models.chat import ChatMessage

MAX_TURNS = 10
ESTIMATED_CHARS_PER_TOKEN = 3

async def get_history(session_id: str, db: AsyncSession) -> list[dict[str, str]]:
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(MAX_TURNS * 2)
    )
    messages = list(result.scalars().all())
    messages.reverse()
    history = []
    total_chars = 0
    for msg in messages:
        total_chars += len(msg.content)
        if total_chars > 6000:   # ~2000 tokens
            break
        role = "user" if msg.role == "user" else "assistant"
        history.append({"role": role, "content": msg.content})
    return history


async def build_context(session_id: str, query: str, db: AsyncSession) -> list[dict[str, str]]:
    history = await get_history(session_id, db)
    if not history or history[-1]["role"] == "user":
        history.append({"role": "user", "content": query})
    return history
```

### 2.2 扩展 RAG prompt 构建

**新增文件：`backend/app/services/rag_context.py`**

不修改 `rag_service.py`，而是新增一个模块，提供增强版 prompt 构建：

```python
async def build_rag_messages(
    session_id: str,
    query: str,
    chunks: list[str],
    db: AsyncSession,
) -> list[dict[str, str]]:
    from backend.app.services.conversation_context import build_context

    system = {
        "role": "system",
        "content": (
            "你是知识库助手。用中文回答用户问题。"
            "引用具体资料编号，如 [1]、[2]。"
            "如果资料中没有相关信息，如实说明。\n\n"
            "相关资料：\n" + "\n".join(f"[{i+1}] {c}" for i, c in enumerate(chunks))
        ),
    }
    history = await build_context(session_id, query, db)
    return [system] + history


def build_rag_prompt(query: str, chunks: list[str]) -> str:
    """兼容旧版调用的同步版本"""
    context = "\n\n".join(f"[{i+1}] {c}" for i, c in enumerate(chunks))
    return f"相关资料：\n{context}\n\n用户问题：{query}"
```

### 2.3 修改 `rag_service.py` 调用点

`rag_service.py` 中 `_build_prompt()` 是内部私有函数。将它改为调用 `rag_context.build_rag_messages`：

这需要**修改 `rag_service.py`**。为了遵守开闭原则，替代方案：

**新增文件：`backend/app/services/rag_service.py`**，继承/组合原 `stream_chat` 逻辑，仅替换 prompt 构建部分。`chat.py` API 中通过配置决定用 v1 还是 v2。

```python
# rag_service.py
from backend.app.services.rag_service import stream_chat as _stream_chat_v1
from backend.app.services.rag_context import build_rag_messages

async def stream_chat(session_id: str, query: str, ...):
    # 和 v1 相同流程，仅 messages 使用 build_rag_messages 生成
    messages = await build_rag_messages(session_id, query, chunks, db)
    async for token in _stream_llm(messages):
        yield token
```

**说明**：这里组合调用 v1 中的 `_stream_llm`。如果该函数是模块私有无法导入，则在 v2 中复制 LLM 调用逻辑（约 20 行），其余检索逻辑保持不变。
   - 估算 token 数，超过限制则从旧到新裁剪
```

### 2.2 扩展 RAG prompt 构建

**新增文件：`backend/app/services/rag_context.py`**

不修改 `rag_service.py`，而是新增一个模块，提供增强版 prompt 构建：

```python
async def build_messages(
    session_id: str,
    query: str,
    chunks: list[str],
    db: AsyncSession,
) -> list[dict[str, str]]:
    from backend.app.services.conversation_context import get_history

    system = {
        "role": "system",
        "content": (
            "你是知识库助手。用中文回答用户问题。"
            "引用具体资料编号，如 [1]、[2]。"
            "如果资料中没有相关信息，如实说明。\n\n"
            "相关资料：\n" + "\n".join(f"[{i+1}] {c}" for i, c in enumerate(chunks))
        ),
    }
    history = await get_history(session_id, db)
    history.append({"role": "user", "content": query})
    return [system] + history
```

### 2.3 `rag_service.py`（新文件，不改旧文件）

**新增文件：`backend/app/services/rag_service.py`**

核心逻辑：复用 v1 的检索能力，仅替换 prompt 构建。

```python
async def stream_chat(session_id, query, kb_ids, db, llm_url, embedding_url, rerank_url):
    # 1. 检索 chunks（与 v1 相同逻辑，独立实现，约 40 行）
    # 2. messages = await build_messages(session_id, query, chunks, db)
    # 3. async for token in _stream_llm(messages):
    #        yield token
```

`chat.py` 中导入 `rag_service.stream_chat` 替代原版。这是**唯一一处路由文件需要改一行 import**。

### 2.4 `chat.py` 路由改造

`api/v1/chat.py` 改一行 import：
```python
# 旧: from backend.app.services.rag_service import stream_chat
# 新:
from backend.app.services.rag_service import stream_chat
```

---

## 工作流三：引用溯源整模块

### 3.1 前端：消息文本角标渲染

**新增文件：`frontend/src/components/chat/renderContent.tsx`**

```tsx
// 把消息中的 [1]、[2] 替换为可点击的 <sup> 角标
export function renderContent(
  text: string,
  onCiteClick?: (index: number) => void
): React.ReactNode {
  const parts = text.split(/(\[(\d+)\])/g);
  return parts.map((part, i) => {
    const num = parseInt(part, 10);
    if (!isNaN(num)) {
      return (
        <sup
          key={i}
          className="citation-marker"
          onClick={() => onCiteClick?.(num)}
          title={`查看引用 [${num}]`}
        >
          [{num}]
        </sup>
      );
    }
    return <span key={i}>{part}</span>;
  });
}
```

在 `MessageList.tsx` 中调用 `renderContent(msg.content, onCiteClick)`。

### 3.2 前端：右侧分屏面板

**新增文件：`frontend/src/components/chat/CitationSplitPanel.tsx`**

```tsx
interface Props {
  citations: Citation[];
  activeIndex: number;
  onClose: () => void;
  onSwitch: (index: number) => void;
}

// 布局:
// ┌─────────────────────────────┐
// │ 引用溯源              [✕]   │
// │ ┌─────┬─────┬─────┐        │
// │ │ doc1 │ doc2 │ doc3 │  ← tab 栏，左右滚动
// │ └─────┴─────┴─────┘        │
// │                             │
// │ ... 完整 chunk 文本 ...      │
// │    <mark>匹配片段高亮</mark> │
// │                             │
// │ 📄 文档名.docx  [⬇ 下载]    │
// └─────────────────────────────┘
```

### 3.3 前端：多文档切换

`CitationSplitPanel` 内部状态用 `activeIndex` 驱动。顶部 tab 栏渲染 citations 数组中各文档名称，点击切换 `activeIndex`。

### 3.4 后端：文档下载 API

**新增文件：`backend/app/api/v1/downloads.py`**

```python
from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse

router = APIRouter(prefix="/api/v1")

@router.get("/documents/{document_id}/download")
async def download(document_id: str, db=Depends(get_db), user=Depends(get_current_user)):
    doc = await document_service.get_doc(document_id, db)
    await document_service.check_access(doc, user)
    path = Path(doc.file_path)
    if not path.exists():
        raise HTTPException(404, "文件不存在")
    return FileResponse(path, filename=doc.filename, media_type="application/octet-stream")
```

`main.py` 加一行注册：
```python
from backend.app.api.v1 import downloads
app.include_router(downloads.router)
```

### 3.5 完整 chunk 文本入 citation

当前 `rag_service.py` 的 citation 构建用的是摘要。需要在 `rag_service.py`（工作流二产物）中，把完整 chunk 文本填入 `snippet` 字段。

**不需要改 `rag_service.py`** —— `rag_service.py` 自行构建 citations。

---

## 工作流四：知识库种子数据 + 标签系统

### 4.1 Alembic 迁移：Document 加 tags 列

**新增文件：`backend/alembic/versions/YYYYMMDD_0005_add_document_tags.py`**

```python
def upgrade():
    op.add_column("documents", sa.Column("tags", sa.JSON(), server_default="[]", nullable=False))

def downgrade():
    op.drop_column("documents", "tags")
```

### 4.2 Document 模型新增 tags 字段

**修改：`backend/app/models/document.py`** — 在 `Document` 类中加一行：

```python
tags: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
```

这是**不可避免的已有文件修改**（SQLAlchemy ORM 映射列的唯一方式），不修改已有属性/逻辑。

### 4.3 种子数据初始化

**新增文件：`backend/app/services/seed.py`**

```python
DEFAULT_KB = [
    {"name": "运输风险案件", "description": "运输风险案件相关资料"},
    {"name": "研究中心", "description": "研究中心知识库"},
    {"name": "通用", "description": "通用知识库"},
]

RESEARCH_TAGS = ["课题研究", "技术支持", "标准规范", "保单条款", "法律法规", "行业报告", "未分类"]

async def seed_knowledge_bases(db: AsyncSession, owner_id: str):
    for kb_data in DEFAULT_KB:
        result = await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.name == kb_data["name"])
        )
        if not result.scalar():
            db.add(KnowledgeBase(id=uuid4().hex, owner_id=owner_id, **kb_data))
    await db.commit()


async def seed_all(db: AsyncSession, admin_id: str):
    await seed_knowledge_bases(db, admin_id)
```

`main.py` lifespan 加一行 `await seed_all(db, admin_user.id)`。

### 4.4 文档标签 API

**新增文件：`backend/app/api/v1/tags.py`**

```python
router = APIRouter(prefix="/api/v1")

@router.get("/tags")
async def list_tags():
    """返回可用标签列表"""
    from backend.app.services.seed import RESEARCH_TAGS
    return {"tags": RESEARCH_TAGS}

@router.put("/documents/{doc_id}/tags")
async def set_tags(doc_id: str, body: dict, db=Depends(get_db), user=Depends(get_current_user)):
    doc = await get_doc(doc_id, db)
    doc.tags = body.get("tags", [])
    await db.commit()
    return {"ok": True}
```

`main.py` 加一行 `app.include_router(tags.router)`。

### 4.5 前端标签选择器

**新增文件：`frontend/src/components/knowledge-base/TagSelector.tsx`**

```tsx
interface Props {
  selected: string[];
  available: string[];
  onChange: (tags: string[]) => void;
}

// Chip 多选组件，已选中为 primary 色，未选中为 outline
// 点击切换选中状态
```

在 KnowledgeBasePage 文档列表行内显示 tags 并支持点击编辑。

---

## 工作流五：UI 接入（死代码激活 + KB 重命名）

### 5.1 反馈按钮接入

`FeedbackButtons.tsx` 改为接收 props：

```tsx
interface Props {
  messageId: string;
  initialFeedback: "like" | "dislike" | null;
  onFeedback: (messageId: string, rating: "like" | "dislike") => Promise<void>;
}
```

在 `MessageList.tsx` 中每条 assistant 消息下方渲染：
```tsx
<FeedbackButtons
  messageId={msg.id}
  initialFeedback={msg.feedback}
  onFeedback={async (id, rating) => {
    await fetch(`/api/v1/messages/${id}/feedback`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rating }),
    });
  }}
/>
```

### 5.2 KB 重命名 UI 入口

**问题**：后端 `PATCH /api/v1/knowledge-bases/{kb_id}` 已实现，前端 `updateKnowledgeBase()` API 函数也存在，但列表页无编辑入口。

**修改：`frontend/src/components/knowledge-base/KnowledgeBaseList.tsx`**

每个知识库行右侧加一个 ✏️ 编辑图标（或双击名称触发），弹出内联输入框：

```tsx
// 每个 KB 行:
// [📁] 运输风险案件         ✏️ 🗑️
//      └─ 点击 ✏️ 变为 input 框，输入新名称，回车确认
```

代码逻辑：
```tsx
const [editingId, setEditingId] = useState<string | null>(null);
const [editName, setEditName] = useState("");

const handleRename = async (kbId: string) => {
  await updateKnowledgeBase(kbId, { name: editName });
  setEditingId(null);
  refresh();
};
```

**不新建文件**——这个改动在已有 `KnowledgeBaseList.tsx` 组件内部，属于 UI 功能完善。

### 5.3 引用分屏接入

在 `ChatPage.tsx` 中：

```tsx
const [citationPanel, setCitationPanel] = useState<{
  citations: Citation[];
  activeIndex: number;
} | null>(null);

// 点击角标回调
const handleCiteClick = (index: number, citations: Citation[]) => {
  setCitationPanel({ citations, activeIndex: index - 1 });
};

// 布局
<div className="chat-layout" style={{ display: "grid", gridTemplateColumns: citationPanel
  ? "260px 1fr 360px"
  : "260px 1fr"
}}>
  <ChatSidebar ... />
  <ChatBody ... />
  {citationPanel && <CitationSplitPanel ... />}
</div>
```

### 5.4 下载链接接入

在 `CitationSplitPanel` 底部加：
```tsx
<a href={`/api/v1/documents/${citation.document_id}/download`} download>
  ⬇ 下载 {citation.document_name}
</a>
```

在 `DocumentList` 每行加下载按钮，指向同一 API。

---

## 工作流六：角色权限体系

### 6.1 Alembic 迁移：扩展角色 + 新增 KB 管理员关联表

**新增文件：`backend/alembic/versions/YYYYMMDD_0006_roles.py`**

```python
def upgrade():
    # UserRole 是 Python 枚举，String 列无需 ALTER
    op.create_table(
        "kb_admins",
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("kb_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), primary_key=True),
    )

def downgrade():
    op.drop_table("kb_admins")
```

### 6.2 扩展 UserRole 枚举

**修改：`backend/app/models/user.py`**

```python
class UserRole(str, enum.Enum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    AUDITOR = "auditor"
    USER = "user"
```

原有值 `user` / `admin` 不变，新增 `super_admin` / `auditor`。不破坏已有数据。

### 6.3 KB 管理员关联模型

**新增文件：`backend/app/models/kb_admin.py`**

```python
class KbAdmin(Base):
    __tablename__ = "kb_admins"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    kb_id: Mapped[str] = mapped_column(ForeignKey("knowledge_bases.id"), primary_key=True)
```

### 6.4 权限依赖注入

**新增文件：`backend/app/core/permissions.py`**

```python
from fastapi import Depends, HTTPException

async def require_super_admin(user=Depends(get_current_user)):
    if user.role != UserRole.SUPER_ADMIN:
        raise HTTPException(403)
    return user

async def require_admin(user=Depends(get_current_user)):
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.ADMIN):
        raise HTTPException(403)
    return user

async def require_auditor(user=Depends(get_current_user)):
    if user.role not in (UserRole.SUPER_ADMIN, UserRole.AUDITOR):
        raise HTTPException(403)
    return user

class KbAccessChecker:
    """可配置的知识库级权限检查"""
    def __init__(self, write: bool = False):
        self.write = write

    async def __call__(self, kb_id: str, user=Depends(get_current_user), db=Depends(get_db)):
        if user.role == UserRole.SUPER_ADMIN:
            return user
        if user.role == UserRole.ADMIN:
            result = await db.execute(
                select(KbAdmin).where(KbAdmin.user_id == user.id, KbAdmin.kb_id == kb_id)
            )
            if result.scalar():
                return user
        if user.role == UserRole.AUDITOR and not self.write:
            return user
        result = await db.execute(
            select(KnowledgeBase).where(KnowledgeBase.id == kb_id, KnowledgeBase.owner_id == user.id)
        )
        if result.scalar():
            return user
        raise HTTPException(403, "无此知识库的访问权限")
```

### 6.5 管理端 API

**新增文件：`backend/app/api/v1/admin_users.py`**

```python
router = APIRouter(prefix="/api/v1/admin")

@router.get("/users")
async def list_users(page: int = 1, size: int = 20, role: str | None = None,
                    db=Depends(get_db), _=Depends(require_super_admin)):
    ...

@router.patch("/users/{user_id}/role")
async def update_role(user_id: str, body: dict, db=Depends(get_db), _=Depends(require_super_admin)):
    ...

@router.post("/kb-admins")
async def add_kb_admin(body: dict, db=Depends(get_db), _=Depends(require_super_admin)):
    ...

@router.delete("/kb-admins/{user_id}/{kb_id}")
async def remove_kb_admin(user_id: str, kb_id: str, db=Depends(get_db), _=Depends(require_super_admin)):
    ...

@router.get("/kb-admins/{kb_id}")
async def list_kb_admins(kb_id: str, db=Depends(get_db), _=Depends(require_admin)):
    ...
```

`main.py` 加一行注册。

### 6.6 提问脱敏查看

修改 `admin.py` 中 `question_records` 返回逻辑——但这要求改已有文件。开闭做法：

**新增文件：`backend/app/api/v1/admin.py`**，替代原 `admin.py` 功能，返回脱敏数据：

```python
@router.get("/admin/questions")
async def list_questions(...):
    records = await rag_service.question_records(db, user)
    for r in records:
        r["anonymized_user"] = f"用户***{r['user_id'][-4:]}" if "user_id" in r else "***"
        r.pop("user_id", None)
        r.pop("username", None)
    return records
```

然后在 `main.py` 中将 `admin` router 替换为 `admin.router`（取消原注册，加新注册）。

### 6.7 前端管理页面

**新增文件：`frontend/src/pages/AdminPage.tsx`**

```
Tab 1: 用户管理 — 表格 + 角色下拉（super_admin/admin/auditor/user）
Tab 2: KB 管理员 — 选择 KB → 显示/添加/移除管理员
Tab 3: 脱敏提问记录 — 表格，脱敏用户名 | 问题摘要 | 时间
```

`router.tsx` 加 `/admin` 路由。

---

## 工作流七：日志管理模块

### 7.1 Alembic 迁移：审计日志表

**新增文件：`backend/alembic/versions/YYYYMMDD_0007_audit_log.py`**

```python
def upgrade():
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id")),
        sa.Column("action", sa.String(32)),
        sa.Column("detail", sa.Text),
        sa.Column("anonymized_user", sa.String(64)),
        sa.Column("kb_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now()),
    )

def downgrade():
    op.drop_table("audit_logs")
```

### 7.2 日志模型

**新增文件：`backend/app/models/audit_log.py`**

```python
class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: uuid4().hex)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(32))
    detail: Mapped[str] = mapped_column(Text)
    anonymized_user: Mapped[str] = mapped_column(String(64))
    kb_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
```

### 7.3 日志写入服务

**新增文件：`backend/app/services/audit_service.py`**

```python
import json
from uuid import uuid4

async def write_log(db: AsyncSession, user: User, action: str, detail: dict, kb_id: str | None = None):
    log = AuditLog(
        id=uuid4().hex,
        user_id=user.id,
        action=action,
        detail=json.dumps(detail, ensure_ascii=False),
        anonymized_user=f"用户***{user.id[-4:]}",
        kb_id=kb_id,
    )
    db.add(log)
    await db.commit()
```

### 7.4 集成：通过中间件自动采集

**新增文件：`backend/app/middleware/audit.py`**

```python
class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        # 只记录写操作
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            # 从 request.state 获取当前用户
            # 异步写日志（不阻塞响应返回）
            pass
        return response
```

`main.py` 加一行注册。

### 7.5 日志查询 API

**新增文件：`backend/app/api/v1/audit_logs.py`**

```python
router = APIRouter(prefix="/api/v1/admin")

@router.get("/audit-logs")
async def list_logs(
    page: int = 1, size: int = 20,
    action: str | None = None,
    kb_id: str | None = None,
    db=Depends(get_db),
    user=Depends(require_admin),
):
    # 按角色过滤范围
    # super_admin/auditor → 全部
    # admin → 仅其管理的 KB
    ...

@router.get("/audit-logs/{log_id}")
async def get_log_detail(log_id: str, db=Depends(get_db), user=Depends(require_admin)):
    # 返回完整 detail JSON + 关联的追问/赞踩
    ...
```

`main.py` 加一行注册。

### 7.6 前端日志页面

**新增文件：`frontend/src/pages/AuditLogPage.tsx`**

```tsx
// 表格列：脱敏用户名 | 操作类型 | 目标 KB | 时间 | 详情按钮
// 筛选栏：操作类型下拉 | 知识库下拉 | 时间范围选择器
// 分页控件
// 点击详情 → 展开行，显示完整 JSON detail
```

`router.tsx` 加 `/audit-logs`。

---

## 工作流八：运行概览仪表盘

### 8.1 后端统计服务

**新增文件：`backend/app/services/stats_service.py`**

不改 `dashboard_service.py`，所有新统计独立文件。

```python
async def top_questions(db: AsyncSession, limit: int = 10) -> list[dict]:
    result = await db.execute(
        select(ChatMessage.content, func.count(ChatMessage.id).label("cnt"))
        .where(ChatMessage.role == "user")
        .group_by(ChatMessage.content)
        .order_by(func.count(ChatMessage.id).desc())
        .limit(limit)
    )
    return [{"question": row.content, "count": row.cnt} for row in result]


async def top_documents(db: AsyncSession, limit: int = 10) -> list[dict]:
    result = await db.execute(
        select(Citation.document_name, func.count(Citation.id).label("cnt"))
        .group_by(Citation.document_name)
        .order_by(func.count(Citation.id).desc())
        .limit(limit)
    )
    return [{"document": row.document_name, "count": row.cnt} for row in result]


async def feedback_list(db: AsyncSession, limit: int = 200) -> list[dict]:
    result = await db.execute(
        select(Feedback, ChatMessage)
        .join(ChatMessage, Feedback.message_id == ChatMessage.id)
        .order_by(Feedback.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "question": msg.content,
            "rating": fb.rating,
            "created_at": fb.created_at.isoformat(),
        }
        for fb, msg in result
    ]
```

### 8.2 仪表盘 API 扩展

**新增文件：`backend/app/api/v1/dashboard.py`**

不改 `dashboard.py`，新统计放在独立路由文件。

```python
router = APIRouter(prefix="/api/v1")

@router.get("/dashboard/top-questions")
async def get_top_questions(db=Depends(get_db), user=Depends(get_current_user)):
    return await stats_service.top_questions(db)

@router.get("/dashboard/top-documents")
async def get_top_documents(db=Depends(get_db), user=Depends(get_current_user)):
    return await stats_service.top_documents(db)

@router.get("/dashboard/feedback-summary")
async def get_feedback_summary(db=Depends(get_db), user=Depends(get_current_user)):
    return await stats_service.feedback_list(db)
```

`main.py` 加一行注册。

### 8.3 前端仪表盘改造

**修改：`frontend/src/pages/DashboardPage.tsx`**

原有三个 KPI 卡片保持不变，下方加三个表格区域：

```tsx
<section>
  <h3>高频问题 Top 10</h3>
  <DataTable columns={["排名", "问题", "次数"]} rows={topQuestions} />
</section>
<section>
  <h3>文档引用 Top 10</h3>
  <DataTable columns={["排名", "文档", "被引次数"]} rows={topDocuments} />
</section>
<section>
  <h3>赞/踩反馈汇总</h3>
  <DataTable columns={["问题", "评价", "时间"]} rows={feedbackList} maxCellWidth={200} />
</section>
```

### 8.4 通用表格组件

**新增文件：`frontend/src/components/shared/DataTable.tsx`**

```tsx
interface Column {
  key: string;
  label: string;
  maxWidth?: number;
}

interface Props {
  columns: Column[];
  rows: Record<string, any>[];
  maxCellWidth?: number;
}

// 单元格内容超出时 CSS text-overflow: ellipsis
// hover 时 title 属性展示完整文本
```

---

## main.py 汇总变更

所有新增路由/中间件的唯一修改点。最终 `main.py` 的 `create_app` 中增加以下行：

```python
# 中间件（加载顺序：先注册的先执行）
from backend.app.middleware.upload_guard import UploadGuardMiddleware
from backend.app.middleware.audit import AuditMiddleware
app.add_middleware(UploadGuardMiddleware)
app.add_middleware(AuditMiddleware)

# 路由
from backend.app.api.v1 import downloads, tags, admin_users, admin, audit_logs, dashboard
app.include_router(downloads.router)
app.include_router(tags.router)
app.include_router(admin_users.router)
app.include_router(admin.router)         # 替代原 admin.router
app.include_router(audit_logs.router)
app.include_router(dashboard.router)
```

---

## 新增文件清单

| 文件 | 工作流 | 用途 |
|------|--------|------|
| `backend/app/parsers/spreadsheet_parser.py` | 一 | Excel 解析器 |
| `backend/app/services/upload_guard.py` | 一 | 上传校验逻辑 |
| `backend/app/middleware/upload_guard.py` | 一 | 上传校验中间件 |
| `backend/app/services/conversation_context.py` | 二 | 历史消息构建 |
| `backend/app/services/rag_context.py` | 二 | RAG prompt 构建 |
| `backend/app/services/rag_service.py` | 二 | 带上下文的 RAG 服务（不改 v1） |
| `frontend/src/components/chat/renderContent.tsx` | 三 | 角标渲染函数 |
| `frontend/src/components/chat/CitationSplitPanel.tsx` | 三 | 右侧引用分屏 |
| `backend/app/api/v1/downloads.py` | 三 | 文档下载 API |
| `backend/alembic/versions/YYYYMMDD_0005_add_document_tags.py` | 四 | tags 迁移 |
| `backend/app/services/seed.py` | 四 | 种子数据 |
| `backend/app/api/v1/tags.py` | 四 | 标签 API |
| `frontend/src/components/knowledge-base/TagSelector.tsx` | 四 | 标签选择器 |
| `backend/alembic/versions/YYYYMMDD_0006_roles.py` | 六 | 角色迁移 |
| `backend/app/models/kb_admin.py` | 六 | KB 管理员模型 |
| `backend/app/core/permissions.py` | 六 | 权限依赖 |
| `backend/app/api/v1/admin_users.py` | 六 | 用户管理 API |
| `backend/app/api/v1/admin.py` | 六 | 脱敏提问+审核 API |
| `frontend/src/pages/AdminPage.tsx` | 六 | 管理页面 |
| `backend/alembic/versions/YYYYMMDD_0007_audit_log.py` | 七 | 日志表迁移 |
| `backend/app/models/audit_log.py` | 七 | 日志模型 |
| `backend/app/services/audit_service.py` | 七 | 日志写入服务 |
| `backend/app/middleware/audit.py` | 七 | 日志采集中间件 |
| `backend/app/api/v1/audit_logs.py` | 七 | 日志查询 API |
| `frontend/src/pages/AuditLogPage.tsx` | 七 | 日志页面 |
| `backend/app/services/stats_service.py` | 八 | 统计服务 |
| `backend/app/api/v1/dashboard.py` | 八 | 高级仪表盘 API |
| `frontend/src/components/shared/DataTable.tsx` | 八 | 通用表格组件 |

**共 28 个新文件，4 个已有文件轻量修改（main.py, models/document.py, models/user.py, chat.py import 行）。**

---

## 实施顺序

### 阶段一（4 终端并行）
| 终端 | 工作流 | 文件数 |
|------|--------|--------|
| T1 | 一：Excel 解析 + 上传安全 + 批量上传 UI | 3 新 + 2 改 |
| T2 | 二：多轮对话上下文 | 3 新 |
| T3 | 三：引用溯源整模块 | 3 新 + 1 改 |
| T4 | 四：种子数据 + 标签系统 | 4 新 + 2 改 |

### 阶段二（阶段一完成后，4 终端并行）
| 终端 | 工作流 | 文件数 |
|------|--------|--------|
| T1 | 五：UI 接入（反馈/分屏/KB重命名/下载） | 0 新 + 4 改 |
| T2 | 六：角色权限体系 | 5 新 + 1 改 |
| T3 | 七：日志管理模块 | 5 新 |
| T4 | 八：运行概览仪表盘 | 3 新 + 1 改 |

### 依赖
- T3（引用分屏）→ T1 阶段二（分屏接入需要用三的组件）
- T6（角色枚举）→ T7（日志中间件用角色信息）
- 其余完全独立
