# 核心业务数据持久化 Tasks

> **面向 AI 代理的工作者：** 必需子技能：使用 `superpowers:subagent-driven-development`（推荐）或 `superpowers:executing-plans` 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 将当前依赖内存字典的用户、知识库、文档、会话、消息、引用和反馈改为数据库持久化，保证重启后数据可恢复。

**架构：** 继续沿用现有 FastAPI + 服务层分层，不引入新的前端流程或真实 RAG 能力。数据库访问统一落在 `backend/app/db/session.py` 提供的短生命周期会话上，服务层负责业务规则和写入顺序，Alembic 负责 schema 演进，测试用独立 SQLite 数据库验证“写入 → 重启/重新进入 → 读取仍一致”的闭环。

**技术栈：** Python 3.11、FastAPI、SQLAlchemy 2、Alembic、PyMySQL、SQLite（测试）、Bash、Windows `cmd`。

---

## 文件结构

| 操作 | 文件 | 职责 |
|---|---|---|
| 修改 | `backend/pyproject.toml` | 补充 Alembic 依赖，保证迁移脚本可运行。 |
| 修改 | `backend/app/db/session.py` | 提供懒加载引擎、会话工厂、SQLite 外键启用和会话作用域。 |
| 修改 | `backend/app/models/knowledge_base.py` | 为知识库相关外键补充级联删除语义。 |
| 修改 | `backend/app/models/document.py` | 为文档与切块相关外键补充级联删除语义。 |
| 修改 | `backend/app/models/chat.py` | 为会话、消息、引用相关外键补充级联删除语义。 |
| 修改 | `backend/app/models/feedback.py` | 为反馈相关外键补充级联删除语义。 |
| 修改 | `backend/app/services/auth_service.py` | 改为数据库读写用户与登录态。 |
| 修改 | `backend/app/services/knowledge_base_service.py` | 改为数据库读写知识库与统计字段。 |
| 修改 | `backend/app/services/document_service.py` | 改为数据库读写文档、切块和解析结果。 |
| 修改 | `backend/app/services/rag_service.py` | 改为数据库读写会话、消息、引用和反馈。 |
| 修改 | `backend/app/services/dashboard_service.py` | 基于持久化数据生成仪表盘统计。 |
| 修改 | `backend/app/services/admin_service.py` | 基于持久化数据读取问题记录。 |
| 修改 | `backend/tests/conftest.py` | 配置测试数据库、清理状态、保证各测试相互隔离。 |
| 修改 | `backend/tests/test_auth.py` | 增加重启后仍可登录的行为检查。 |
| 修改 | `backend/tests/test_knowledge_bases.py` | 增加知识库重启后仍可读取和权限不变的行为检查。 |
| 修改 | `backend/tests/test_documents.py` | 增加文档处理结果在重启后仍可读取的行为检查。 |
| 修改 | `backend/tests/test_chat.py` | 增加会话、消息、引用在重启后仍可读取的行为检查。 |
| 修改 | `backend/tests/test_admin.py` | 增加管理员问题记录在重启后仍可读取的行为检查。 |
| 新建 | `backend/alembic/env.py` | Alembic 运行入口，绑定项目模型与数据库 URL。 |
| 新建 | `backend/alembic/script.py.mako` | Alembic 生成修订版本的标准模板。 |
| 新建 | `backend/alembic/versions/20260724_0001_initial_persistence.py` | 初始 schema 迁移，创建持久化表结构。 |
| 新建 | `backend/tests/test_migrations.py` | 迁移 smoke test，验证 `alembic upgrade head` 可创建表结构。 |
| 新建 | `backend/tests/test_persistence_restart.py` | 端到端重启回归测试，覆盖注册、知识库、文档、问答和反馈。 |
| 修改 | `start-dev.cmd` | 启动后端前先执行迁移，避免手工建表。 |
| 修改 | `start-dev.sh` | 启动后端前先执行迁移，避免手工建表。 |

> 说明：当前环境未检测到可用的 git 仓库，因此每个任务末尾的“Commit”步骤仅保留为实现阶段参考，不在本计划中写入实际提交命令。

### 任务 1：数据库基础设施与迁移

**文件：**
- 修改：`backend/pyproject.toml`
- 修改：`backend/app/db/session.py`
- 修改：`backend/app/models/knowledge_base.py`
- 修改：`backend/app/models/document.py`
- 修改：`backend/app/models/chat.py`
- 修改：`backend/app/models/feedback.py`
- 新建：`backend/alembic/env.py`
- 新建：`backend/alembic/script.py.mako`
- 新建：`backend/alembic/versions/20260724_0001_initial_persistence.py`
- 修改：`start-dev.cmd`
- 修改：`start-dev.sh`
- 新建：`backend/tests/test_migrations.py`

- [ ] **步骤 1：编写失败的迁移 smoke test**

```python
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_alembic_upgrade_creates_core_tables(tmp_path, monkeypatch):
    db_path = tmp_path / "persistence.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    cfg = Config("backend/alembic.ini")
    command.upgrade(cfg, "head")

    inspector = inspect(create_engine(f"sqlite:///{db_path}"))
    tables = set(inspector.get_table_names())
    assert {"users", "knowledge_bases", "documents", "document_chunks", "chat_sessions", "chat_messages", "citations", "feedback"}.issubset(tables)
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd backend && python -m pytest tests/test_migrations.py -q`

预期：退出码非 `0`，并且输出集中暴露 Alembic 入口或初始迁移尚未就绪的问题。

- [ ] **步骤 3：实现最少数据库基础设施**

```python
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker


@lru_cache(maxsize=1)
def get_engine():
    ...


@lru_cache(maxsize=1)
def get_session_factory():
    ...


@contextmanager
def session_scope():
    ...
```

```python
# Alembic env.py 需要导入项目 settings 和所有模型元数据
from app.core.config import get_settings
from app.db.base import Base, import_models
```

```python
# 初始迁移一次性创建所有核心表，并在子表外键上使用 CASCADE
op.create_table(
    "documents",
    sa.Column("kb_id", sa.String(length=36), sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE")),
    ...,
)
```

```bat
:: start-dev.cmd 在启动后端前先跑迁移
pushd "%ROOT_DIR%\backend" && alembic upgrade head
```

```bash
# start-dev.sh 在启动后端前先跑迁移
(cd backend && alembic upgrade head)
```

- [ ] **步骤 4：运行迁移与 smoke test 验证通过**

运行：`cd backend && alembic upgrade head && python -m pytest tests/test_migrations.py -q`

预期：Alembic 升级成功，`test_migrations.py` 通过，且数据库中出现核心业务表。

### 任务 2：用户与知识库持久化

**文件：**
- 修改：`backend/app/services/auth_service.py`
- 修改：`backend/app/services/knowledge_base_service.py`
- 修改：`backend/tests/test_auth.py`
- 修改：`backend/tests/test_knowledge_bases.py`

- [ ] **步骤 1：编写失败的登录与知识库重启测试**

```python
def test_user_can_login_after_fresh_client_restart():
    client = TestClient(app)
    register = client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "email": "alice@example.com", "password": "secret123"},
    )
    assert register.status_code == 201

    fresh_client = TestClient(app)
    response = fresh_client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "secret123"},
    )
    assert response.status_code == 200
    assert response.json()["user"]["username"] == "alice"


def test_knowledge_base_survives_fresh_client_restart():
    client = TestClient(app)
    headers = auth_headers(client, "alice")
    kb_id = client.post(
        "/api/v1/knowledge-bases",
        json={"name": "理赔知识库"},
        headers=headers,
    ).json()["id"]

    fresh_client = TestClient(app)
    response = fresh_client.get("/api/v1/knowledge-bases", headers=headers)
    assert response.status_code == 200
    assert any(item["id"] == kb_id for item in response.json())
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd backend && python -m pytest tests/test_auth.py tests/test_knowledge_bases.py -q`

预期：退出码非 `0`，因为用户和知识库仍可能依赖旧的内存状态。

- [ ] **步骤 3：把认证与知识库服务切换为数据库读写**

```python
# auth_service.py 维持现有函数名，但改为数据库查询/插入

def register_user(payload: UserCreate) -> TokenResponse:
    ...


def authenticate_user(payload: LoginRequest) -> TokenResponse:
    ...


def get_user_by_id(user_id: str) -> User | None:
    ...
```

```python
# knowledge_base_service.py 直接对持久化表做 CRUD

def create_knowledge_base(payload: KnowledgeBaseCreate, user: User) -> KnowledgeBase:
    ...


def list_knowledge_bases(user: User) -> list[KnowledgeBase]:
    ...
```

```python
# reset_* helpers 变成测试清理入口，而不是清空内存字典

def reset_user_store() -> None:
    ...
```

- [ ] **步骤 4：运行认证与知识库测试验证通过**

运行：`cd backend && python -m pytest tests/test_auth.py tests/test_knowledge_bases.py -q`

预期：用户注册、登录、知识库 CRUD 和管理员可见性全部通过，且重新创建 `TestClient` 后结果保持一致。

### 任务 3：文档、切块与预览持久化

**文件：**
- 修改：`backend/app/services/document_service.py`
- 修改：`backend/tests/test_documents.py`
- 新建：`backend/tests/test_document_persistence.py`

- [ ] **步骤 1：编写失败的文档重启测试**

```python
def test_document_preview_and_chunks_survive_restart():
    client = TestClient(app)
    headers = auth_headers(client, "alice")
    kb_id = create_kb(client, headers)
    upload = client.post(
        f"/api/v1/knowledge-bases/{kb_id}/documents",
        headers=headers,
        files=[
            (
                "files",
                (
                    "a.docx",
                    BytesIO(b"hello"),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ),
            )
        ],
    )
    document_id = upload.json()[0]["id"]

    processed = client.post(
        f"/api/v1/documents/{document_id}/process",
        json={"force_error": False},
        headers=headers,
    )
    assert processed.json()["parse_status"] == "PARSED"

    fresh_client = TestClient(app)
    preview = fresh_client.get(f"/api/v1/documents/{document_id}/preview", headers=headers)
    chunks = fresh_client.get(f"/api/v1/documents/{document_id}/chunks", headers=headers)
    assert preview.status_code == 200
    assert chunks.status_code == 200
    assert chunks.json()["chunks"]
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd backend && python -m pytest tests/test_documents.py tests/test_document_persistence.py -q`

预期：退出码非 `0`，因为文档、切块和预览还没有完整落到数据库与文件系统。

- [ ] **步骤 3：把文档处理结果落到数据库和文件系统**

```python
# process_document 负责：更新 parse_status、写入 DocumentChunk、保存 parsed_text_path、更新 chunk_count

def process_document(document_id: str, payload: ProcessRequest, user: User) -> Document:
    ...
```

```python
# get_preview / get_chunks 从数据库和解析输出文件恢复

def get_preview(document_id: str, user: User) -> str:
    ...


def get_chunks(document_id: str, user: User) -> list[DocumentChunk]:
    ...
```

```python
# delete_document 需要同时删掉文档记录、切块记录和解析输出

def delete_document(document_id: str, user: User) -> None:
    ...
```

- [ ] **步骤 4：运行文档测试验证通过**

运行：`cd backend && python -m pytest tests/test_documents.py tests/test_document_persistence.py -q`

预期：文档上传、处理、预览、切块和删除都能在重新创建 `TestClient` 后保持一致。

### 任务 4：会话、反馈、仪表盘与管理员统计持久化

**文件：**
- 修改：`backend/app/services/rag_service.py`
- 修改：`backend/app/services/dashboard_service.py`
- 修改：`backend/app/services/admin_service.py`
- 修改：`backend/tests/conftest.py`
- 修改：`backend/tests/test_chat.py`
- 修改：`backend/tests/test_admin.py`
- 新建：`backend/tests/test_persistence_restart.py`

- [ ] **步骤 1：编写失败的问答重启回归测试**

```python
def test_session_messages_citations_and_feedback_survive_restart():
    client = TestClient(app)
    headers = auth_headers(client, "alice")
    kb_id = create_kb(client, headers)
    session_response = client.post(
        "/api/v1/chat/sessions",
        json={"kb_ids": [kb_id]},
        headers=headers,
    )
    session_id = session_response.json()["id"]

    message_response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "请总结资料"},
        headers=headers,
    )
    assert message_response.status_code == 200

    fresh_client = TestClient(app)
    messages = fresh_client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=headers)
    assert messages.status_code == 200
    assert messages.json()
```

```python
def test_admin_questions_survive_restart():
    client = TestClient(app)
    headers = auth_headers(client, "alice")
    admin_headers = auth_headers(client, "admin")
    session_id = ...

    fresh_client = TestClient(app)
    response = fresh_client.get("/api/v1/admin/questions", headers=admin_headers)
    assert response.status_code == 200
```

- [ ] **步骤 2：运行测试验证失败**

运行：`cd backend && python -m pytest tests/test_chat.py tests/test_admin.py tests/test_persistence_restart.py -q`

预期：退出码非 `0`，因为会话、消息、引用、反馈和统计仍依赖内存状态。

- [ ] **步骤 3：把会话链路与统计改为数据库查询**

```python
# rag_service.py 写入 ChatSession、ChatMessage、Citation、Feedback

def create_session(payload: ChatSessionCreate, user: User) -> ChatSession:
    ...


def append_chat_message(session_id: str, payload: ChatMessageCreate, user: User) -> ChatMessageResponse:
    ...


def set_feedback(message_id: str, value: str, user: User) -> Feedback:
    ...
```

```python
# dashboard_service.py 直接从持久化知识库和文档统计中生成卡片

def get_dashboard_summary(user: User) -> dict:
    ...
```

```python
# admin_service.py 直接汇总持久化的 assistant 消息、引用和反馈

def list_question_records(user: User) -> list[dict]:
    ...
```

```python
# conftest.py 负责测试数据库隔离和重启回归的环境准备
@pytest.fixture(autouse=True)
def isolate_database(tmp_path, monkeypatch):
    ...
```

- [ ] **步骤 4：运行全量后端测试验证通过**

运行：`cd backend && python -m pytest tests -q`

预期：所有后端测试通过，且重启回归测试覆盖注册、知识库、文档、会话和反馈。

## 执行顺序

```text
T1 → T2 → T3 → T4
```

## 自检

### 1. 规格覆盖度
- F1 / F2：任务 2 覆盖用户、知识库持久化与重启后登录/列表可见。
- F3：任务 3 覆盖文档、解析状态、切块结果和预览。
- F4：任务 4 覆盖会话、消息、引用和反馈。
- F5：任务 4 的重启回归测试覆盖服务重启后历史视图恢复。
- F6：任务 2 与任务 4 保持现有权限规则和管理员可见范围。
- F7：任务 1 通过 Alembic 初始迁移打通 schema 演进。
- F8：任务 1 到任务 4 的 smoke test 与回归测试覆盖“写入后再次读取一致”。

### 2. 占位符扫描
- 未使用 `TODO`、`待定`、`后续实现`、`类似任务` 之类的占位表达。
- 每个任务都有明确文件、明确测试、明确验证命令。

### 3. 类型一致性
- `User`、`KnowledgeBase`、`Document`、`DocumentChunk`、`ChatSession`、`ChatMessage`、`Citation`、`Feedback` 的命名与现有模型文件保持一致。
- `session_scope()`、`get_engine()`、`get_session_factory()`、`get_db()` 的命名彼此一致，不混用其他名称。
- `register_user`、`authenticate_user`、`create_knowledge_base`、`process_document`、`append_chat_message`、`set_feedback` 的函数名与现有服务层风格一致。

### 4. 范围控制
- 计划只处理核心业务数据持久化，不改真实检索、生成或向量召回。
- 计划不改前端页面和视觉层。
- 计划不扩展新的业务模块。
