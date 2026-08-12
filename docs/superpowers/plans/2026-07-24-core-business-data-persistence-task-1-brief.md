# 任务 1 简报：数据库基础设施与迁移

## 项目位置
项目路径：`D:/myproject/RAG搭建/my-rag`。

## 全局约束
- 只实现核心业务数据持久化，不接真实 RAG、向量召回或 UI 重构。
- 遵循 TDD：先写失败测试，运行看到预期失败，再写最少实现，最后运行验证。
- 当前目录不是 git 仓库，不能 commit，也不能依赖 git diff。
- 保持现有 API 合同和项目风格。

## 目标
建立数据库基础设施与 Alembic 初始迁移：
- 补充 Alembic 依赖。
- 提供懒加载 engine、session factory、session_scope 和 get_db。
- 为 SQLite 启用外键约束。
- 创建 Alembic env、模板和初始迁移。
- 为核心表创建 schema：users、knowledge_bases、documents、document_chunks、chat_sessions、chat_messages、citations、feedback。
- 启动脚本在拉起后端前执行迁移。

## 文件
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

## TDD 步骤
1. 编写失败测试 `backend/tests/test_migrations.py`：

```python
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_alembic_upgrade_creates_core_tables(tmp_path, monkeypatch):
    db_path = tmp_path / "persistence.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")

    inspector = inspect(create_engine(f"sqlite:///{db_path}"))
    tables = set(inspector.get_table_names())
    assert {
        "users",
        "knowledge_bases",
        "documents",
        "document_chunks",
        "chat_sessions",
        "chat_messages",
        "citations",
        "feedback",
    }.issubset(tables)
```

2. 运行：`cd backend && python -m pytest tests/test_migrations.py -q`。
   - 预期：失败，原因是 Alembic 入口或迁移尚未就绪。

3. 实现最少代码：
   - 在 `pyproject.toml` 依赖中加入 `alembic>=1.13.0`。
   - `session.py` 改为懒加载配置，提供 `get_engine()`、`get_session_factory()`、`session_scope()`、`get_db()`、`reset_engine_cache()`。
   - `env.py` 读取 `get_settings().database_url`，导入 `Base` 和 `import_models()`。
   - 初始迁移创建上述 8 张表，字段与现有模型一致；子表外键使用 `ondelete="CASCADE"`。
   - 模型外键同步设置 `ondelete="CASCADE"`。
   - `start-dev.cmd` / `start-dev.sh` 在启动后端前执行 `alembic upgrade head`。

4. 运行验证：
   - `cd backend && alembic upgrade head && python -m pytest tests/test_migrations.py -q`
   - 预期：迁移成功，测试通过。

## 报告要求
把完整报告写入：`D:/myproject/RAG搭建/my-rag/docs/superpowers/plans/2026-07-24-core-business-data-persistence-task-1-report.md`。

报告必须包含：
- 状态：DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED
- 修改文件清单
- 红灯测试命令和失败摘要
- 绿灯测试命令和通过摘要
- 自审结果
- 未解决疑虑