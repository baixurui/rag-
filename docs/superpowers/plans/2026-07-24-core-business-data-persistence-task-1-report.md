# 任务 1 报告：数据库基础设施与迁移

状态：DONE_WITH_CONCERNS

## 修改文件清单
- `backend/pyproject.toml`
- `backend/app/db/session.py`
- `backend/app/models/document.py`
- `backend/app/models/chat.py`
- `backend/app/models/knowledge_base.py`
- `backend/app/models/feedback.py`
- `backend/alembic/env.py`
- `backend/alembic/script.py.mako`
- `backend/alembic/versions/20260724_0001_initial_persistence.py`
- `backend/tests/test_migrations.py`
- `start-dev.cmd`
- `start-dev.sh`

## 红灯测试
命令：`cd backend && python -m pytest tests/test_migrations.py -q`

结果：失败，`ModuleNotFoundError: No module named 'alembic'`。这证明迁移依赖/入口尚未就绪。

## 根因与修正
- 新增 `backend/alembic` 后，`python -m pip install -e .` 暴露 setuptools 自动发现多个顶层包：`app`、`alembic`、`storage`。
- 修正方式是在 `backend/pyproject.toml` 中显式配置 setuptools 包发现，只包含 `app*`，排除 `alembic*` 和 `storage*`。
- 安装依赖后，发现 `python -m alembic` 在当前环境不可用，因此启动脚本使用 `alembic upgrade head` CLI。

## 绿灯测试
命令：`alembic upgrade head && python -m pytest tests/test_migrations.py -q`

结果：通过，输出 `1 passed, 1 warning in 0.27s`。

## 自审
- Alembic 初始迁移创建 8 张核心表。
- 启动脚本会在启动后端前运行迁移。
- 模型外键已补充级联删除语义。
- `session.py` 提供 `get_engine()`、`get_session_factory()`、`session_scope()`、`get_db()` 和 `reset_engine_cache()`。

## 未解决疑虑
- 测试输出有 Alembic 配置的 `path_separator` 弃用警告，不阻塞功能，但后续可在 `alembic.ini` 中补充配置以消除警告。
- 任务 1 只建立 schema 与迁移入口，业务服务仍未切换到数据库读写。