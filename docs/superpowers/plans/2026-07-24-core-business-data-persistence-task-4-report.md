# 任务 4 报告：会话、反馈、仪表盘与管理员统计持久化

## 状态
DONE

## 修改文件清单
- D:/myproject/RAG搭建/my-rag/backend/app/services/rag_service.py
- D:/myproject/RAG搭建/my-rag/backend/app/db/session.py
- D:/myproject/RAG搭建/my-rag/backend/tests/conftest.py
- D:/myproject/RAG搭建/my-rag/backend/tests/test_admin.py
- D:/myproject/RAG搭建/my-rag/backend/tests/test_persistence_restart.py

## 红灯测试命令和失败摘要
命令：`python -m pytest tests/test_chat.py tests/test_admin.py tests/test_persistence_restart.py -q`

结果：预期失败，2 failed, 4 passed。
- `tests/test_persistence_restart.py::test_session_messages_citations_and_feedback_survive_restart`：reload `rag_service` 后读取会话消息返回 404，证明会话/消息仍依赖模块级内存。
- `tests/test_admin.py::test_admin_can_view_question_records_with_feedback`：管理员问题列表返回 403，暴露测试 helper 只修改脱管用户对象，管理员角色未持久化。

## 绿灯测试命令和通过摘要
命令：`python -m pytest tests/test_chat.py tests/test_admin.py tests/test_persistence_restart.py -q`

结果：6 passed in 0.57s。

## 最终后端验证命令和摘要
命令：`python -m pytest tests -q`

结果：33 passed, 1 warning in 2.03s。

警告：Alembic 配置缺少 `path_separator` 的 DeprecationWarning，属于既有配置告警，本任务未修改。

## 自审结果
- 已按 TDD 新增重启持久化端到端测试，并先看到预期失败。
- `rag_service.py` 已将会话、消息、引用、反馈和管理员问题记录改为数据库读写。
- `stream_chat()` 继续复用 `append_chat_message()`，保持现有 SSE 合同。
- `set_feedback()` 支持按消息权限保存并覆盖已有反馈。
- `list_messages()` 从数据库读取消息并预填充现有 API 转换层使用的引用缓存，保持返回合同不变。
- `tests/conftest.py` 增加 RAG 表清理，避免数据库持久化后测试互相污染。
- `tests/test_admin.py` 的管理员 helper 改为持久化修改用户角色，匹配数据库 auth 行为。
- `dashboard_service.py` 现有实现已基于持久化知识库列表和文档计数计算统计，未做不必要修改。

## 修复审查发现
- 新增 `tests/test_chat_persistence_quality.py`，覆盖三项质量回归：mock 引用不污染文档列表、清空引用缓存后仍可从数据库返回引用、仪表盘从持久化消息统计今日问答。
- 新增迁移 `20260724_0003_allow_mock_citations_without_document_rows.py`，允许 mock citation 不绑定真实 `Document` / `DocumentChunk` 行。
- 更新 `Citation.document_id` 和 `Citation.chunk_id` 为可空外键，mock 引用不再创建假文档和假切块。
- `chat.py` 的消息响应改为读取 message 上的 `citations` 属性，`rag_service.list_messages()` 从数据库查询 citation 后挂载，避免依赖旧模块缓存造成假阳性。
- `dashboard_service.py` 改为从持久化 `KnowledgeBase`、`Document`、`ChatMessage` 聚合统计，今日问答不再硬编码为 `0`。

修复后验证命令：
```bash
python -m pytest tests/test_chat.py tests/test_admin.py tests/test_persistence_restart.py tests/test_chat_persistence_quality.py -q && python -m pytest tests -q
```

结果：相关测试 `9 passed in 0.79s`；完整后端测试 `36 passed, 1 warning in 2.23s`。

## 未解决疑虑
- 完整测试存在 1 个 Alembic DeprecationWarning，与本任务无关。
