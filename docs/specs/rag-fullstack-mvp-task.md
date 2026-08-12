# 企业级 RAG 知识库系统全栈 MVP Tasks

## 文件清单

| 操作 | 文件 | 职责 |
|------|------|------|
| 新建 | `docker-compose.yml` | 本地 MySQL、Redis、Qdrant、Milvus 可选 profile 基础设施 |
| 新建 | `.env.example` | 全栈环境变量示例 |
| 新建 | `backend/pyproject.toml` | 后端依赖、测试与工具配置 |
| 新建 | `backend/alembic.ini` | 数据库迁移配置 |
| 新建 | `backend/app/main.py` | FastAPI 应用入口与路由注册 |
| 新建 | `backend/app/api/deps.py` | 当前用户、数据库、权限依赖 |
| 新建 | `backend/app/api/v1/auth.py` | 注册、登录、当前用户接口 |
| 新建 | `backend/app/api/v1/dashboard.py` | 首页统计接口 |
| 新建 | `backend/app/api/v1/knowledge_bases.py` | 知识库 CRUD 接口 |
| 新建 | `backend/app/api/v1/documents.py` | 文档上传、预览、切块接口 |
| 新建 | `backend/app/api/v1/chat.py` | 会话和 SSE 流式问答接口 |
| 新建 | `backend/app/api/v1/feedback.py` | 回答反馈接口 |
| 新建 | `backend/app/api/v1/admin.py` | 管理员全局查询接口 |
| 新建 | `backend/app/core/config.py` | 环境变量配置 |
| 新建 | `backend/app/core/security.py` | 密码哈希与 JWT |
| 新建 | `backend/app/core/errors.py` | 统一异常响应 |
| 新建 | `backend/app/db/session.py` | SQLAlchemy 会话 |
| 新建 | `backend/app/db/base.py` | ORM 基类和模型导入 |
| 新建 | `backend/app/models/user.py` | 用户模型 |
| 新建 | `backend/app/models/knowledge_base.py` | 知识库模型 |
| 新建 | `backend/app/models/document.py` | 文档和切块模型 |
| 新建 | `backend/app/models/chat.py` | 会话、消息和引用模型 |
| 新建 | `backend/app/models/feedback.py` | 反馈模型 |
| 新建 | `backend/app/schemas/auth.py` | 认证请求响应结构 |
| 新建 | `backend/app/schemas/knowledge_base.py` | 知识库请求响应结构 |
| 新建 | `backend/app/schemas/document.py` | 文档请求响应结构 |
| 新建 | `backend/app/schemas/chat.py` | 聊天请求响应结构 |
| 新建 | `backend/app/schemas/admin.py` | 管理端响应结构 |
| 新建 | `backend/app/services/auth_service.py` | 认证业务 |
| 新建 | `backend/app/services/permission_service.py` | 资源访问校验 |
| 新建 | `backend/app/services/dashboard_service.py` | 首页统计业务 |
| 新建 | `backend/app/services/knowledge_base_service.py` | 知识库业务 |
| 新建 | `backend/app/services/document_service.py` | 文档业务 |
| 新建 | `backend/app/services/document_processing_service.py` | 文档处理流水线 |
| 新建 | `backend/app/services/rag_service.py` | RAG 问答编排 |
| 新建 | `backend/app/services/admin_service.py` | 管理员查询业务 |
| 新建 | `backend/app/parsers/base.py` | 文档解析接口 |
| 新建 | `backend/app/parsers/mineru_parser.py` | PDF 和图片解析器 |
| 新建 | `backend/app/parsers/office_parser.py` | Word 解析器 |
| 新建 | `backend/app/chunking/markdown_chunker.py` | Markdown 语义切块 |
| 新建 | `backend/app/clients/embedding_client.py` | bge-m3 客户端 |
| 新建 | `backend/app/clients/reranker_client.py` | bge-reranker-base 客户端 |
| 新建 | `backend/app/clients/llm_client.py` | qwen2.5-7B 流式客户端 |
| 新建 | `backend/app/clients/mineru_client.py` | MinERU API 客户端 |
| 新建 | `backend/app/vector_stores/base.py` | 向量库适配器接口 |
| 新建 | `backend/app/vector_stores/qdrant_store.py` | Qdrant 适配器 |
| 新建 | `backend/app/vector_stores/milvus_store.py` | Milvus 适配器 |
| 新建 | `backend/app/workers/document_worker.py` | 文档处理后台任务入口 |
| 新建 | `backend/tests/test_auth.py` | 认证和角色测试 |
| 新建 | `backend/tests/test_permissions.py` | 权限隔离测试 |
| 新建 | `backend/tests/test_knowledge_bases.py` | 知识库接口测试 |
| 新建 | `backend/tests/test_documents.py` | 文档上传、状态、预览测试 |
| 新建 | `backend/tests/test_chunking.py` | 切块测试 |
| 新建 | `backend/tests/test_chat.py` | 问答、引用、SSE 测试 |
| 新建 | `backend/tests/test_admin.py` | 管理员全局视图测试 |
| 新建 | `frontend/package.json` | 前端依赖和脚本 |
| 新建 | `frontend/index.html` | Vite HTML 入口 |
| 新建 | `frontend/src/main.tsx` | React 应用入口 |
| 新建 | `frontend/src/app/router.tsx` | 页面路由 |
| 新建 | `frontend/src/app/providers.tsx` | 全局 Provider |
| 新建 | `frontend/src/app/layout.tsx` | 应用壳布局 |
| 新建 | `frontend/src/api/client.ts` | HTTP 客户端 |
| 新建 | `frontend/src/api/auth.ts` | 认证 API |
| 新建 | `frontend/src/api/knowledgeBases.ts` | 知识库 API |
| 新建 | `frontend/src/api/documents.ts` | 文档 API |
| 新建 | `frontend/src/api/chat.ts` | 聊天和 SSE API |
| 新建 | `frontend/src/api/admin.ts` | 管理员 API |
| 新建 | `frontend/src/pages/LoginPage.tsx` | 登录页 |
| 新建 | `frontend/src/pages/RegisterPage.tsx` | 注册页 |
| 新建 | `frontend/src/pages/DashboardPage.tsx` | 首页 |
| 新建 | `frontend/src/pages/KnowledgeBasePage.tsx` | 知识库管理页 |
| 新建 | `frontend/src/pages/ChatPage.tsx` | 智能问答页 |
| 新建 | `frontend/src/pages/AdminQuestionsPage.tsx` | 管理员问题记录页 |
| 新建 | `frontend/src/components/auth/AuthHero.tsx` | 登录注册左侧产品展示 |
| 新建 | `frontend/src/components/dashboard/SummaryCards.tsx` | 首页统计卡片 |
| 新建 | `frontend/src/components/knowledge-base/KnowledgeBaseList.tsx` | 知识库列表 |
| 新建 | `frontend/src/components/knowledge-base/FileUploadPanel.tsx` | 文件上传区域 |
| 新建 | `frontend/src/components/knowledge-base/DocumentList.tsx` | 文件列表 |
| 新建 | `frontend/src/components/knowledge-base/DocumentPreview.tsx` | 文件预览 |
| 新建 | `frontend/src/components/knowledge-base/ChunkPreview.tsx` | 切块预览 |
| 新建 | `frontend/src/components/chat/MessageList.tsx` | 消息列表 |
| 新建 | `frontend/src/components/chat/ChatInput.tsx` | 聊天输入框 |
| 新建 | `frontend/src/components/chat/CitationPanel.tsx` | 右侧引用区 |
| 新建 | `frontend/src/components/chat/FeedbackButtons.tsx` | 赞踩反馈 |
| 新建 | `frontend/src/components/layout/ScrollArea.tsx` | 统一滚动容器 |
| 新建 | `frontend/src/stores/authStore.ts` | 登录态和角色状态 |
| 新建 | `frontend/src/stores/uiStore.ts` | UI 状态 |
| 新建 | `frontend/src/styles/theme.css` | 浅色企业级主题变量 |
| 新建 | `frontend/src/styles/global.css` | 全局布局和滚动规则 |
| 新建 | `frontend/src/types/auth.ts` | 认证类型 |
| 新建 | `frontend/src/types/knowledgeBase.ts` | 知识库类型 |
| 新建 | `frontend/src/types/document.ts` | 文档类型 |
| 新建 | `frontend/src/types/chat.ts` | 聊天类型 |
| 新建 | `frontend/tests/auth.test.tsx` | 登录注册页面测试 |
| 新建 | `frontend/tests/permissions.test.tsx` | 角色导航测试 |
| 新建 | `frontend/tests/knowledge-base.test.tsx` | 知识库页面测试 |
| 新建 | `frontend/tests/chat.test.tsx` | 流式问答交互测试 |

## T1: 搭建基础设施配置

**文件：** `docker-compose.yml`, `.env.example`  
**依赖：** 无  
**步骤：**
1. 编写 MySQL、Redis、Qdrant 服务配置。
2. 为 Milvus 增加可选 profile 或独立服务配置。
3. 编写后端、前端、数据库、向量库、MinERU 和 vLLM 地址相关环境变量示例。

**验证：** `docker compose config`，期望配置解析成功且包含 MySQL、Redis、Qdrant 服务。

## T2: 初始化后端项目骨架

**文件：** `backend/pyproject.toml`, `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/errors.py`  
**依赖：** T1  
**步骤：**
1. 配置 FastAPI、SQLAlchemy、Pydantic、pytest、httpx、认证、文档解析、向量库客户端依赖。
2. 创建 FastAPI 应用入口、健康检查接口和统一 API 路由前缀。
3. 创建配置读取和统一错误响应结构。

**验证：** `cd backend && python -m pytest --collect-only`，期望 pytest 能收集测试且无导入错误。

## T3: 先写认证与权限测试

**文件：** `backend/tests/test_auth.py`, `backend/tests/test_permissions.py`  
**依赖：** T2  
**步骤：**
1. 编写注册、登录、当前用户接口测试。
2. 编写管理员和普通用户角色识别测试。
3. 编写普通用户不能访问他人资源、管理员可访问全局资源的权限测试。

**验证：** `cd backend && python -m pytest tests/test_auth.py tests/test_permissions.py`，期望测试运行并因功能尚未实现而失败。

## T4: 实现数据库模型与迁移基础

**文件：** `backend/alembic.ini`, `backend/app/db/session.py`, `backend/app/db/base.py`, `backend/app/models/user.py`, `backend/app/models/knowledge_base.py`, `backend/app/models/document.py`, `backend/app/models/chat.py`, `backend/app/models/feedback.py`  
**依赖：** T3  
**步骤：**
1. 配置数据库连接和 ORM 基类。
2. 实现 User、KnowledgeBase、Document、DocumentChunk、ChatSession、ChatMessage、Citation、Feedback 模型。
3. 配置模型关系、枚举、时间字段和必要索引。

**验证：** `cd backend && python -m pytest tests/test_auth.py tests/test_permissions.py`，期望失败原因推进到接口或服务未实现，而不是模型导入错误。

## T5: 实现认证和权限模块

**文件：** `backend/app/core/security.py`, `backend/app/api/deps.py`, `backend/app/schemas/auth.py`, `backend/app/services/auth_service.py`, `backend/app/services/permission_service.py`, `backend/app/api/v1/auth.py`  
**依赖：** T4  
**步骤：**
1. 实现密码哈希、密码校验、JWT 创建和解析。
2. 实现注册、登录、当前用户接口。
3. 实现管理员校验和资源归属校验工具。
4. 注册认证路由到 FastAPI 应用。

**验证：** `cd backend && python -m pytest tests/test_auth.py tests/test_permissions.py`，期望认证相关测试通过，权限测试中未接入业务资源的部分可继续失败。

## T6: 先写知识库接口测试

**文件：** `backend/tests/test_knowledge_bases.py`  
**依赖：** T5  
**步骤：**
1. 编写普通用户创建、查看、编辑、删除自己知识库的测试。
2. 编写管理员可以查看所有知识库的测试。
3. 编写普通用户不能查看或修改他人知识库的测试。

**验证：** `cd backend && python -m pytest tests/test_knowledge_bases.py`，期望测试因接口未实现而失败。

## T7: 实现知识库与 Dashboard 后端

**文件：** `backend/app/schemas/knowledge_base.py`, `backend/app/services/knowledge_base_service.py`, `backend/app/api/v1/knowledge_bases.py`, `backend/app/services/dashboard_service.py`, `backend/app/api/v1/dashboard.py`  
**依赖：** T6  
**步骤：**
1. 实现知识库请求响应结构。
2. 实现按角色过滤的知识库 CRUD。
3. 实现 Dashboard 统计接口，管理员返回全局统计，普通用户返回个人统计。
4. 注册知识库和 Dashboard 路由。

**验证：** `cd backend && python -m pytest tests/test_knowledge_bases.py tests/test_permissions.py`，期望知识库权限测试通过。

## T8: 先写文档上传与切块测试

**文件：** `backend/tests/test_documents.py`, `backend/tests/test_chunking.py`  
**依赖：** T7  
**步骤：**
1. 编写文件批量上传后生成 Document 记录和状态的测试。
2. 编写文档预览和切块列表权限测试。
3. 编写 Markdown 标题、段落和上下文前缀切块测试。
4. 编写解析失败时状态变为 FAILED 并保存失败原因的测试。

**验证：** `cd backend && python -m pytest tests/test_documents.py tests/test_chunking.py`，期望测试因文档功能未实现而失败。

## T9: 实现解析器、切块器和文档管理后端

**文件：** `backend/app/schemas/document.py`, `backend/app/parsers/base.py`, `backend/app/parsers/mineru_parser.py`, `backend/app/parsers/office_parser.py`, `backend/app/chunking/markdown_chunker.py`, `backend/app/services/document_service.py`, `backend/app/services/document_processing_service.py`, `backend/app/api/v1/documents.py`, `backend/app/workers/document_worker.py`  
**依赖：** T8  
**步骤：**
1. 实现文档请求响应结构和上传保存逻辑。
2. 实现 MinERU 解析器接口封装，支持 PDF 和图片解析调用。
3. 实现 Word 本地文本解析。
4. 实现 Markdown 标题优先、段落边界和上下文前缀切块。
5. 实现处理状态流转、失败原因保存、预览和切块列表接口。

**验证：** `cd backend && python -m pytest tests/test_documents.py tests/test_chunking.py`，期望文档和切块测试通过。

## T10: 先写模型客户端和向量库测试

**文件：** `backend/tests/test_chat.py`  
**依赖：** T9  
**步骤：**
1. 使用 mock 客户端编写 embedding、rerank、LLM 流式返回测试。
2. 编写向量召回按 owner_id 和 kb_id 过滤的测试。
3. 编写 SSE 事件包含文本增量、引用和完成事件的测试。

**验证：** `cd backend && python -m pytest tests/test_chat.py`，期望测试因 RAG 功能未实现而失败。

## T11: 实现模型客户端和向量库适配器

**文件：** `backend/app/clients/embedding_client.py`, `backend/app/clients/reranker_client.py`, `backend/app/clients/llm_client.py`, `backend/app/clients/mineru_client.py`, `backend/app/vector_stores/base.py`, `backend/app/vector_stores/qdrant_store.py`, `backend/app/vector_stores/milvus_store.py`  
**依赖：** T10  
**步骤：**
1. 实现 bge-m3 embedding 客户端，支持批量文本和查询向量。
2. 实现 bge-reranker-base 重排客户端。
3. 实现 qwen2.5-7B 流式生成客户端。
4. 实现 MinERU API 客户端。
5. 实现 VectorStoreAdapter、QdrantAdapter 和 MilvusAdapter 基础能力。

**验证：** `cd backend && python -m pytest tests/test_chat.py`，期望失败原因推进到 RAG 编排或接口未实现，而不是客户端导入错误。

## T12: 实现 RAG 问答、反馈和管理员后端

**文件：** `backend/app/schemas/chat.py`, `backend/app/schemas/admin.py`, `backend/app/services/rag_service.py`, `backend/app/services/admin_service.py`, `backend/app/api/v1/chat.py`, `backend/app/api/v1/feedback.py`, `backend/app/api/v1/admin.py`, `backend/tests/test_admin.py`  
**依赖：** T11  
**步骤：**
1. 实现会话创建、会话列表和消息列表接口。
2. 实现 SSE 流式问答接口，保存用户消息、助手消息和引用记录。
3. 实现反馈写入和更新接口。
4. 实现管理员全局问题、文档、知识库查询接口。
5. 补充管理员接口测试。

**验证：** `cd backend && python -m pytest tests/test_chat.py tests/test_admin.py tests/test_permissions.py`，期望问答、引用、反馈和管理员权限测试通过。

## T13: 运行后端完整测试

**文件：** `backend/tests/*`  
**依赖：** T12  
**步骤：**
1. 运行后端全部测试。
2. 修复与本计划相关的失败。
3. 确认外部服务相关测试使用 mock，不依赖真实 AutoDL 或 MinERU 服务。

**验证：** `cd backend && python -m pytest`，期望所有后端测试通过。

## T14: 初始化前端项目和应用壳

**文件：** `frontend/package.json`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/app/router.tsx`, `frontend/src/app/providers.tsx`, `frontend/src/app/layout.tsx`, `frontend/src/styles/theme.css`, `frontend/src/styles/global.css`, `frontend/src/components/layout/ScrollArea.tsx`, `frontend/src/stores/authStore.ts`, `frontend/src/stores/uiStore.ts`  
**依赖：** T13  
**步骤：**
1. 配置 React、TypeScript、Vite、测试工具和基础脚本。
2. 创建全局 Provider、路由、应用壳布局和登录态存储。
3. 实现浅色企业级主题和独立滚动容器基础样式。

**验证：** `cd frontend && npm test -- --run --passWithNoTests`，期望测试命令可运行且无项目初始化错误。

## T15: 先写前端认证和权限导航测试

**文件：** `frontend/tests/auth.test.tsx`, `frontend/tests/permissions.test.tsx`  
**依赖：** T14  
**步骤：**
1. 编写登录页、注册页渲染测试。
2. 编写登录注册左侧产品展示区域测试。
3. 编写管理员可见管理入口、普通用户不可见管理入口测试。

**验证：** `cd frontend && npm test -- --run tests/auth.test.tsx tests/permissions.test.tsx`，期望测试因页面未实现而失败。

## T16: 实现前端认证页面和 API 客户端

**文件：** `frontend/src/api/client.ts`, `frontend/src/api/auth.ts`, `frontend/src/types/auth.ts`, `frontend/src/pages/LoginPage.tsx`, `frontend/src/pages/RegisterPage.tsx`, `frontend/src/components/auth/AuthHero.tsx`  
**依赖：** T15  
**步骤：**
1. 实现 HTTP 客户端、token 注入和错误处理。
2. 实现登录、注册、当前用户 API 封装。
3. 实现登录页、注册页和左侧产品介绍动画展示。
4. 实现角色导航显示逻辑。

**验证：** `cd frontend && npm test -- --run tests/auth.test.tsx tests/permissions.test.tsx`，期望认证和权限导航测试通过。

## T17: 先写知识库页面前端测试

**文件：** `frontend/tests/knowledge-base.test.tsx`  
**依赖：** T16  
**步骤：**
1. 编写知识库列表、创建和删除交互测试。
2. 编写文件上传区、文件列表、处理状态展示测试。
3. 编写文件预览和切块预览独立滚动区域测试。

**验证：** `cd frontend && npm test -- --run tests/knowledge-base.test.tsx`，期望测试因页面未实现而失败。

## T18: 实现 Dashboard 和知识库管理前端

**文件：** `frontend/src/api/knowledgeBases.ts`, `frontend/src/api/documents.ts`, `frontend/src/types/knowledgeBase.ts`, `frontend/src/types/document.ts`, `frontend/src/pages/DashboardPage.tsx`, `frontend/src/pages/KnowledgeBasePage.tsx`, `frontend/src/components/dashboard/SummaryCards.tsx`, `frontend/src/components/knowledge-base/KnowledgeBaseList.tsx`, `frontend/src/components/knowledge-base/FileUploadPanel.tsx`, `frontend/src/components/knowledge-base/DocumentList.tsx`, `frontend/src/components/knowledge-base/DocumentPreview.tsx`, `frontend/src/components/knowledge-base/ChunkPreview.tsx`  
**依赖：** T17  
**步骤：**
1. 实现 Dashboard 统计卡片。
2. 实现知识库列表、创建、编辑、删除交互。
3. 实现批量文件上传区域和文件列表。
4. 实现文件预览和切块预览面板。
5. 确保文件列表、预览和切块区域使用独立滚动容器。

**验证：** `cd frontend && npm test -- --run tests/knowledge-base.test.tsx`，期望知识库页面测试通过。

## T19: 先写聊天页面前端测试

**文件：** `frontend/tests/chat.test.tsx`  
**依赖：** T18  
**步骤：**
1. 编写知识库选择和消息列表渲染测试。
2. 编写回车发送、组合键换行测试。
3. 编写流式文本增量渲染测试。
4. 编写右侧引用文本块展示和赞踩反馈测试。

**验证：** `cd frontend && npm test -- --run tests/chat.test.tsx`，期望测试因聊天页面未实现而失败。

## T20: 实现智能问答和管理员前端

**文件：** `frontend/src/api/chat.ts`, `frontend/src/api/admin.ts`, `frontend/src/types/chat.ts`, `frontend/src/pages/ChatPage.tsx`, `frontend/src/pages/AdminQuestionsPage.tsx`, `frontend/src/components/chat/MessageList.tsx`, `frontend/src/components/chat/ChatInput.tsx`, `frontend/src/components/chat/CitationPanel.tsx`, `frontend/src/components/chat/FeedbackButtons.tsx`  
**依赖：** T19  
**步骤：**
1. 实现聊天 API 和 SSE 流式读取。
2. 实现消息列表、输入框、回车发送和组合键换行。
3. 实现右侧引用文本块展示区域。
4. 实现回答赞踩反馈按钮。
5. 实现管理员问题记录页面。
6. 确保对话区和引用区使用独立滚动容器。

**验证：** `cd frontend && npm test -- --run tests/chat.test.tsx tests/permissions.test.tsx`，期望聊天和管理员入口测试通过。

## T21: 运行前端完整测试和构建

**文件：** `frontend/src/*`, `frontend/tests/*`  
**依赖：** T20  
**步骤：**
1. 运行前端全部测试。
2. 运行前端生产构建。
3. 修复与本计划相关的测试或构建失败。

**验证：** `cd frontend && npm test -- --run && npm run build`，期望测试和构建通过。

## T22: 端到端联调验证

**文件：** `backend/app/*`, `frontend/src/*`, `docker-compose.yml`, `.env.example`  
**依赖：** T21  
**步骤：**
1. 启动基础设施和后端服务。
2. 启动前端开发服务。
3. 使用 mock 或真实外部模型服务验证“注册登录 → 创建知识库 → 上传文档 → 解析切块 → 提问 → 流式回答 → 引用展示 → 反馈 → 管理员查看记录”流程。
4. 记录需要真实 AutoDL 和 MinERU 配置才能验证的项目。

**验证：** `docker compose config && cd backend && python -m pytest && cd ../frontend && npm test -- --run && npm run build`，期望配置、后端测试、前端测试和前端构建全部通过。

## 执行顺序

```text
T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T9 → T10 → T11 → T12 → T13 → T14 → T15 → T16 → T17 → T18 → T19 → T20 → T21 → T22
```
