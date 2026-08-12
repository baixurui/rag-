# 任务 4 简报：会话、反馈、仪表盘与管理员统计持久化

## 项目位置
项目路径：`D:/myproject/RAG搭建/my-rag`。

## 全局约束
- 只实现会话、消息、引用、反馈和统计持久化，不接真实 RAG、向量召回或 UI 重构。
- 遵循 TDD：先写失败测试，运行看到预期失败，再写最少实现，最后运行验证。
- 当前目录不是 git 仓库，不能 commit，也不能依赖 git diff。
- 保持现有 API 合同和项目风格。
- 任务 1/2/3 已完成：Alembic、数据库 session、用户、知识库、文档和切块持久化可用。

## 目标
把会话、消息、引用、反馈、仪表盘统计和管理员问题记录从内存字典改为数据库读写。

## 文件
- 修改：`backend/app/services/rag_service.py`
- 修改：`backend/app/services/dashboard_service.py`
- 修改：`backend/app/services/admin_service.py`
- 修改：`backend/tests/conftest.py`
- 修改：`backend/tests/test_chat.py`
- 修改：`backend/tests/test_admin.py`
- 新建：`backend/tests/test_persistence_restart.py`

## TDD 步骤
1. 新建 `backend/tests/test_persistence_restart.py`，增加端到端重启测试：

```python
from importlib import reload
from io import BytesIO

from fastapi.testclient import TestClient

from app.main import app
from app.services import rag_service
from app.services.auth_service import reset_user_store
from app.services.knowledge_base_service import reset_knowledge_base_store
from tests.test_documents import auth_headers, create_kb


def test_session_messages_citations_and_feedback_survive_restart() -> None:
    reset_user_store()
    reset_knowledge_base_store()
    client = TestClient(app)
    headers = auth_headers(client, "alice")
    admin_headers = auth_headers(client, "admin", role="ADMIN")
    kb_id = create_kb(client, headers)

    session_response = client.post(
        "/api/v1/chat/sessions",
        json={"title": "测试会话", "kb_ids": [kb_id]},
        headers=headers,
    )
    assert session_response.status_code == 201
    session_id = session_response.json()["id"]

    message_response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "请总结资料"},
        headers=headers,
    )
    assert message_response.status_code == 200
    assistant_id = message_response.json()["assistantMessage"]["id"]

    feedback_response = client.put(
        f"/api/v1/messages/{assistant_id}/feedback",
        json={"value": "LIKE"},
        headers=headers,
    )
    assert feedback_response.status_code == 200

    reload(rag_service)
    fresh_client = TestClient(app)

    messages = fresh_client.get(f"/api/v1/chat/sessions/{session_id}/messages", headers=headers)
    assert messages.status_code == 200
    assert [item["role"] for item in messages.json()] == ["USER", "ASSISTANT"]
    assert messages.json()[1]["citations"]

    admin_questions = fresh_client.get("/api/v1/admin/questions", headers=admin_headers)
    assert admin_questions.status_code == 200
    assert admin_questions.json()[0]["feedback"] == "LIKE"
```

2. 运行红灯：`cd backend && python -m pytest tests/test_chat.py tests/test_admin.py tests/test_persistence_restart.py -q`。
   - 预期：新增测试失败，因为会话、消息、引用、反馈和统计仍依赖模块级内存。

3. 实现最少代码：
   - `rag_service.py` 用 `session_scope()` 持久化 `ChatSession`、`ChatMessage`、`Citation`、`Feedback`。
   - `create_session()` 校验知识库权限后写入数据库。
   - `list_sessions()`、`get_session()`、`update_session()`、`delete_session()` 从数据库读写，并保持权限规则。
   - `append_chat_message()` 创建用户消息、助手消息和引用记录；引用可继续使用模拟内容，但必须保存到数据库。
   - `stream_chat()` 继续复用 `append_chat_message()`。
   - `set_feedback()` 按消息权限保存或覆盖反馈。
   - `question_records()` 或 `admin_service.py` 从数据库汇总助手消息、引用和反馈。
   - `dashboard_service.py` 从持久化知识库和文档数据计算统计。

4. 运行绿灯：`cd backend && python -m pytest tests/test_chat.py tests/test_admin.py tests/test_persistence_restart.py -q`。
   - 预期：全部通过。

5. 运行最终后端验证：`cd backend && python -m pytest tests -q`。
   - 预期：全部后端测试通过。

## 报告要求
把完整报告写入：`D:/myproject/RAG搭建/my-rag/docs/superpowers/plans/2026-07-24-core-business-data-persistence-task-4-report.md`。

报告必须包含：
- 状态：DONE / DONE_WITH_CONCERNS / NEEDS_CONTEXT / BLOCKED
- 修改文件清单
- 红灯测试命令和失败摘要
- 绿灯测试命令和通过摘要
- 最终后端验证命令和摘要
- 自审结果
- 未解决疑虑