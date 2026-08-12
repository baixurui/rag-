# Figma 前端后端适配实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 让 `D:\myproject\RAG搭建\rag\cyx\frontend\src\app` 里的 Figma 前端可以直接调用 `my-rag/backend` FastAPI 后端。

**架构：** 在后端增加 Figma 契约兼容层，优先适配前端字段和路由，同时保留现有 MVP 测试。模型客户端默认读取用户提供的 AutoDL/vLLM 地址，测试使用 mock，不依赖真实外部服务。

**技术栈：** FastAPI、Pydantic、pytest、SSE、AutoDL vLLM bge-m3/bge-reranker-base/qwen2.5-7B。

---

## 文件结构

- 修改：`backend/app/core/config.py` — 更新 vLLM 默认地址。
- 修改：`.env.example` — 写入 AutoDL vLLM 地址。
- 修改：`backend/app/schemas/auth.py` — 兼容 `name/email/password` 与前端 `UserProfile`。
- 修改：`backend/app/services/auth_service.py` — 支持 email 登录、name 注册、role 小写输出。
- 修改：`backend/app/api/v1/auth.py` — 返回 Figma 前端用户字段。
- 修改：`backend/app/schemas/knowledge_base.py` — 增加 `count/scenario/scenarios`。
- 修改：`backend/app/services/knowledge_base_service.py` — 保存 scenarios。
- 修改：`backend/app/api/v1/knowledge_bases.py` — 返回前端知识库结构。
- 修改：`backend/app/schemas/document.py` — 增加 `DocFile/ChunkPayload/Diagnostics` 前端响应。
- 修改：`backend/app/services/document_service.py` — 文档字段映射、诊断、reindex。
- 修改：`backend/app/api/v1/documents.py` — 支持 `file` 单文件、`files` 批量、chunks payload、diagnostics、reindex。
- 修改：`backend/app/schemas/chat.py` — 增加 Figma 会话、消息、引用结构。
- 修改：`backend/app/services/rag_service.py` — 支持 scenario/knowledgeBaseId、重命名/删除会话、非流式和 GET SSE 流。
- 修改：`backend/app/api/v1/chat.py` — 增加 Figma 前端聊天路由。
- 新建：`backend/tests/test_figma_contract.py` — 端到端契约测试。

## 任务 1：写 Figma 契约红灯测试

- [ ] 编写 `backend/tests/test_figma_contract.py`，覆盖：
  - `POST /api/v1/auth/register` body `{ name, email, password }` 返回 `{ user: { name, email, role } }`
  - `POST /api/v1/auth/login` body `{ email, password }`
  - `GET /api/v1/dashboard/summary` 返回 `kpis/usageTrend/knowledgeBaseDistribution`
  - `POST /api/v1/knowledge-bases` body `{ name, scenarios }` 返回 `count/scenario/scenarios`
  - `POST /api/v1/knowledge-bases/{id}/documents` 使用 FormData 字段 `file`
  - `GET /api/v1/documents/{id}/chunks` 返回 `{ document, previewText, chunks }`
  - `GET /api/v1/documents/{id}/diagnostics`
  - `POST /api/v1/documents/{id}/reindex`
  - `POST /api/v1/chat/sessions` body `{ scenario, knowledgeBaseId }`
  - `PATCH /api/v1/chat/sessions/{id}`
  - `GET /api/v1/chat/sessions/{id}/stream?content=...&scenario=...`

- [ ] 运行：`cd backend && python -m pytest tests/test_figma_contract.py -q`
- [ ] 预期：FAIL，失败原因为字段/路由未兼容。

## 任务 2：配置 AutoDL 默认地址

- [ ] 修改 `.env.example`：
  - `VLLM_EMBEDDING_BASE_URL=http://0.0.0.0:8001`
  - `VLLM_RERANKER_BASE_URL=http://0.0.0.0:8002`
  - `VLLM_LLM_BASE_URL=http://0.0.0.0:8000`
- [ ] 修改 `backend/app/core/config.py` 对应默认值。
- [ ] 运行：`cd backend && python -m pytest tests/test_figma_contract.py -q`
- [ ] 预期：配置相关断言通过，其余契约继续失败。

## 任务 3：适配认证契约

- [ ] 修改认证 schema/service/API，支持前端 body 和响应字段。
- [ ] 保留旧测试 `{ username, password }` 可用。
- [ ] 运行：`cd backend && python -m pytest tests/test_auth.py tests/test_figma_contract.py -q`
- [ ] 预期：认证测试通过。

## 任务 4：适配 Dashboard 与知识库契约

- [ ] Dashboard 返回 `kpis/usageTrend/knowledgeBaseDistribution`。
- [ ] 知识库支持 `scenarios`，响应返回 `count/scenario/scenarios`。
- [ ] 运行：`cd backend && python -m pytest tests/test_knowledge_bases.py tests/test_figma_contract.py -q`
- [ ] 预期：Dashboard 和知识库契约通过。

## 任务 5：适配文档契约

- [ ] 上传接口支持 `file` 和 `files`。
- [ ] 文档响应返回 `id/knowledgeBaseId/name/type/size/uploadedAt/status`。
- [ ] chunks 返回 `ChunkPayload`。
- [ ] 新增 diagnostics 和 reindex。
- [ ] 运行：`cd backend && python -m pytest tests/test_documents.py tests/test_chunking.py tests/test_figma_contract.py -q`
- [ ] 预期：文档契约通过。

## 任务 6：适配聊天契约

- [ ] 会话创建支持 `scenario/knowledgeBaseId`。
- [ ] 增加 session rename/delete。
- [ ] 增加非流式 `POST /messages`。
- [ ] 增加前端 GET SSE `/stream`，事件 data 为 JSON。
- [ ] 消息响应返回 `role/text/citations/createdAt`。
- [ ] 运行：`cd backend && python -m pytest tests/test_chat.py tests/test_admin.py tests/test_figma_contract.py -q`
- [ ] 预期：聊天契约通过。

## 任务 7：完整验证

- [ ] 运行：`cd backend && python -m pytest`
- [ ] 预期：全部后端测试通过。
- [ ] 运行：`docker compose config`
- [ ] 预期：配置解析成功。
