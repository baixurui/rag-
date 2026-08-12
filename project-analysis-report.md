# my-rag 项目结构化分析报告

> 分析路径：`D:\myproject\RAG搭建\my-rag`  
> 分析原则：只基于仓库内文件；未找到的信息明确标注为「未找到相关文件」。

## 维度 1：项目骨架

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 目录结构 | 项目是前后端分离：后端在 `backend/app/main.py:1`、前端在 `frontend/src/main.tsx:1`；未找到顶层 `src/` 或 `lib/` 目录。前端使用 `frontend/src/`，后端使用 `backend/app/`。 | 优点：前后端边界清楚。缺点：问题中提到的 `src/` / `lib/` 划分在该仓库不适用，后端目录也未按 `lib/` 抽象复用层。 | 新增通用逻辑时，前端放入 `frontend/src/components`、`frontend/src/api`、`frontend/src/stores`；后端按现有 `api`、`services`、`models`、`schemas`、`clients` 分层扩展。 |
| 技术栈 | 后端 Python `>=3.11`、FastAPI、SQLAlchemy、Pydantic、PyMySQL、Qdrant、Milvus，见 `backend/pyproject.toml:5`、`backend/pyproject.toml:7`、`backend/pyproject.toml:9`、`backend/pyproject.toml:20`。前端 React、Vite、TypeScript、Vitest，见 `frontend/package.json:1`。 | 优点：MVP 技术栈轻量，RAG 相关适配器已预留。缺点：前端依赖全部使用 `latest`，可复现性较弱；后端依赖多为 `>=`，精确版本未锁定。 | 建议固定主要依赖版本，尤其是 FastAPI、SQLAlchemy、Vite、React、Vitest，避免二次开发时因新版本破坏测试或构建。 |
| 启动方式 | Windows 推荐 `start-dev.cmd`，会启动 MySQL、Redis、Qdrant，并分别拉起后端和前端，见 `start-dev.cmd:32`、`start-dev.cmd:37`、`start-dev.cmd:40`。README 记录访问地址：前端 `5173`、后端健康检查 `8010`，见 `readme.md:19`。 | 优点：一键启动体验较好。缺点：README 的后端端口是 `8010`，`.env.example` 默认 `BACKEND_PORT=8000`，存在配置口径不一致，见 `.env.example:5`。 | 本地开发优先使用 `start-dev.cmd`；新增脚本时同步更新 README、`.env.example` 和启动脚本，避免端口漂移。 |
| 构建与命令 | 前端脚本包含 `dev`、`build`、`test`，见 `frontend/package.json:1`。后端未在 `pyproject.toml` 中定义启动脚本，测试通过 pytest 配置发现，见 `backend/pyproject.toml:24`。 | 优点：前端命令明确。缺点：后端缺少标准化脚本入口，依赖启动脚本中的 `uvicorn app.main:app`。 | 建议补充后端开发命令文档，例如 `uvicorn app.main:app --reload`，并统一测试、lint、格式化命令。 |
| 配置文件 | 后端配置由 Pydantic Settings 从 `.env` 读取，见 `backend/app/core/config.py:8`、`backend/app/core/config.py:49`；环境样例在 `.env.example:1`。前端 API 地址读取 `VITE_API_BASE_URL`，见 `frontend/src/api/client.ts:1`。 | 优点：环境变量集中度较高。缺点：前端默认 API 是 `8000`，启动脚本注入的是 `8010`，见 `frontend/src/api/client.ts:1`、`start-dev.cmd:8`。 | 新增配置项时同时更新 `Settings`、`.env.example`、启动脚本；不要在业务代码硬编码外部服务地址或密钥。 |

**评级：⚠️ 警告**  
骨架清晰，但版本锁定、端口一致性和后端命令标准化不足。

## 维度 2：数据层

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 数据库 | 配置上支持 SQLite 默认值和 MySQL 环境变量，见 `backend/app/core/config.py:14`、`.env.example:16`；Docker 启动 MySQL 8.4，见 `docker-compose.yml:2`。 | 优点：本地和容器数据库配置已预留。缺点：当前业务服务实际大量使用内存字典，并未真正落库，例如用户、知识库、文档、会话分别见 `backend/app/services/auth_service.py:9`、`backend/app/services/knowledge_base_service.py:9`、`backend/app/services/document_service.py:15`、`backend/app/services/rag_service.py:13`。 | 不能误以为当前数据持久化已完成；新增生产功能前应先把服务层改为数据库读写，否则重启即丢数据。 |
| ORM | 使用 SQLAlchemy 2 声明式模型，基础类在 `backend/app/db/base.py:1`，engine/session 在 `backend/app/db/session.py:1`。 | 优点：ORM 基础设施存在。缺点：`get_db()` 未被 API 层依赖使用，见 `backend/app/db/session.py:12`；模型与服务层脱节。 | 二次开发应决定是否正式启用 SQLAlchemy Repository / Unit of Work，避免继续扩散内存 Store。 |
| 核心模型 | 用户 `User`，见 `backend/app/models/user.py:16`；知识库 `KnowledgeBase`，见 `backend/app/models/knowledge_base.py:15`；文档与切块 `Document` / `DocumentChunk`，见 `backend/app/models/document.py:18`、`backend/app/models/document.py:35`；会话、消息、引用见 `backend/app/models/chat.py:22`、`backend/app/models/chat.py:33`、`backend/app/models/chat.py:46`；反馈见 `backend/app/models/feedback.py:16`。 | 优点：RAG MVP 实体较完整。缺点：模型关系只靠外键字段表达，没有 SQLAlchemy relationship；部分字段为运行时动态属性，如 `scenarios`、`updatedAt`。 | 新增实体时建议补齐 relationship、索引、约束和迁移，避免 schema 与运行时属性继续分裂。 |
| 实体关系 | 文字 ER：User 1-N KnowledgeBase；KnowledgeBase 1-N Document；Document 1-N DocumentChunk；User 1-N ChatSession；ChatSession 1-N ChatMessage；Assistant Message 1-N Citation；Message 1-N Feedback。外键分布在 `backend/app/models/knowledge_base.py:19`、`backend/app/models/document.py:22`、`backend/app/models/chat.py:37`、`backend/app/models/feedback.py:20`。 | 优点：权限隔离字段 `owner_id` 基本覆盖主要实体。缺点：引用中 `document_id`、`chunk_id` 当前在模拟流程里写死，见 `backend/app/services/rag_service.py:80`。 | 做真实检索后必须让 Citation 指向真实 DocumentChunk，并保证 `owner_id` / `kb_id` 过滤贯穿检索流程。 |
| 迁移 | 存在 `backend/alembic.ini:1`，配置 `script_location = alembic`，见 `backend/alembic.ini:2`；但未找到 `backend/alembic/` 迁移目录。 | 优点：迁移工具方向已选型。缺点：迁移体系未落地，数据库版本无法可靠演进。 | 上线前必须补齐 Alembic env 和首个 migration，并禁止手工改表。 |
| 缓存 | 配置有 Redis URL，见 `backend/app/core/config.py:15`；Docker 有 Redis 服务，见 `docker-compose.yml:21`。业务代码未找到 Redis 客户端或缓存策略。 | 优点：基础设施预留。缺点：当前没有实际缓存逻辑。 | 新增缓存前需定义 key 设计、TTL、失效策略和权限隔离，避免缓存跨用户泄漏。 |

**评级：❌ 危险**  
数据模型看起来完整，但当前业务数据主要在内存中，迁移和持久化没有真正闭环。

## 维度 3：API 层

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 路由总览 | API 总路由挂载在 `/api/v1`，见 `backend/app/main.py:28`；模块 include 在 `backend/app/api/v1/__init__.py:11`。健康检查是 `GET /health`，见 `backend/app/main.py:24`。 | 优点：模块分组清晰。缺点：部分接口返回 Figma 适配格式和正式 schema 混杂。 | 新增端点时统一响应格式和命名风格，避免同时出现 snake_case 与 camelCase 的重复字段。 |
| Auth 端点 | `POST /api/v1/auth/register`、`POST /api/v1/auth/login`、`GET /api/v1/auth/me`，见 `backend/app/api/v1/auth.py:11`、`backend/app/api/v1/auth.py:23`、`backend/app/api/v1/auth.py:37`。 | 优点：注册、登录、当前用户闭环完整。缺点：密码哈希是固定 salt 的 SHA-256，不是依赖中声明的 bcrypt，见 `backend/app/core/security.py:10`。 | 生产前必须改为 `passlib[bcrypt]` 或 Argon2，并处理密码迁移策略。 |
| 知识库端点 | `GET/POST /knowledge-bases`，`GET/PATCH/DELETE /knowledge-bases/{kb_id}`，见 `backend/app/api/v1/knowledge_bases.py:32`、`backend/app/api/v1/knowledge_bases.py:37`、`backend/app/api/v1/knowledge_bases.py:44`、`backend/app/api/v1/knowledge_bases.py:49`、`backend/app/api/v1/knowledge_bases.py:58`。 | 优点：CRUD 完整。缺点：真实数据库和文档级联删除未落地。 | 删除知识库时需同步删除文档、切块、向量和会话关联。 |
| 文档端点 | `GET/POST /knowledge-bases/{kb_id}/documents`，`GET/DELETE /documents/{document_id}`，`GET /preview`、`GET /chunks`、`GET /diagnostics`、`POST /reindex`、`POST /process`，见 `backend/app/api/v1/documents.py:90`、`backend/app/api/v1/documents.py:95`、`backend/app/api/v1/documents.py:110`、`backend/app/api/v1/documents.py:115`、`backend/app/api/v1/documents.py:121`、`backend/app/api/v1/documents.py:127`、`backend/app/api/v1/documents.py:138`、`backend/app/api/v1/documents.py:165`、`backend/app/api/v1/documents.py:170`。 | 优点：上传、预览、切块诊断链路较完整。缺点：上传单文件时同步触发解析，多文件时只创建记录，行为不一致，见 `backend/app/api/v1/documents.py:102`。 | 新增文档处理能力时需统一异步任务行为，并明确状态机。 |
| Chat / Feedback / Admin | Chat 会话和消息接口见 `backend/app/api/v1/chat.py:91`、`backend/app/api/v1/chat.py:120`、`backend/app/api/v1/chat.py:129`；反馈接口 `PUT /messages/{message_id}/feedback`，见 `backend/app/api/v1/feedback.py:11`；管理接口见 `backend/app/api/v1/admin.py:10`、`backend/app/api/v1/admin.py:20`。 | 优点：SSE 流式接口已预留。缺点：回答内容和引用均为模拟数据，见 `backend/app/services/rag_service.py:107`、`backend/app/services/rag_service.py:128`。 | 接入真实 LLM 前端时需定义 SSE 事件协议、错误事件、重试策略和引用结构。 |
| 认证鉴权 | 使用 HTTP Bearer，从 token 解出 user_id 后查内存用户，见 `backend/app/api/deps.py:8`、`backend/app/api/deps.py:11`。Token 是自定义 HMAC 格式，不是标准 JWT，见 `backend/app/core/security.py:28`。 | 优点：依赖注入简单。缺点：项目依赖声明了 `python-jose`，但未使用；Token 缺少标准 JWT header、issuer、audience 等。 | 若对外提供 API，建议切换到标准 JWT，并保持前后端 token 存储和刷新策略一致。 |
| 请求/响应和错误 | Pydantic schema 定义请求响应，例如 auth 在 `backend/app/schemas/auth.py:17`，chat 在 `backend/app/schemas/chat.py:4`；统一错误处理返回 `{code, message}`，见 `backend/app/core/errors.py:12`、`backend/app/core/errors.py:20`。 | 优点：错误响应有统一外形。缺点：普通成功响应没有统一 envelope；错误码只有 `APP_ERROR` 和 `HTTP_ERROR`，业务错误码较粗。 | 新增接口时建议明确是否采用统一 `{code,message,data}`，并沉淀业务错误码枚举。 |
| 中间件 | 全局 CORS 中间件在 `backend/app/main.py:13`；错误处理器在 `backend/app/main.py:22`。 | 优点：跨域和错误处理集中。缺点：未见请求日志、Trace ID、限流、压缩等中间件。 | 若进入生产，需要补充访问日志、请求 ID、异常追踪和速率限制。 |

**评级：⚠️ 警告**  
API 形态较完整，但鉴权、响应规范和真实业务实现还处于 MVP / mock 阶段。

## 维度 4：前端层

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 路由表 | `AppRouter` 只返回 `AppLayout`，见 `frontend/src/app/router.tsx:3`；侧边栏有 `/dashboard`、`/knowledge-bases`、`/chat`、管理员 `/admin/questions` 链接，见 `frontend/src/app/layout.tsx:13`。主内容固定渲染 Dashboard，见 `frontend/src/app/layout.tsx:19`。 | 优点：页面和导航雏形存在。缺点：没有真实路由库，点击链接会触发浏览器跳转但应用不按路径渲染不同页面。 | 新增页面前建议先引入并配置路由，否则功能页面可能无法通过 URL 访问。 |
| 页面 | 已有 Dashboard、KnowledgeBase、Chat、AdminQuestions、Login、Register 页面，文件分布在 `frontend/src/pages/DashboardPage.tsx:3`、`frontend/src/pages/KnowledgeBasePage.tsx:11`、`frontend/src/pages/ChatPage.tsx:9`。 | 优点：核心页面骨架齐全。缺点：登录注册页面是静态表单，未接入 API；App 入口也未渲染登录态保护。 | 新增用户相关功能时需要先补齐认证流程、路由守卫和登录态恢复。 |
| 组件 | 公共组件按领域拆分：认证、Dashboard、Knowledge Base、Chat、Layout，例如 `frontend/src/components/chat/ChatInput.tsx:1`、`frontend/src/components/chat/CitationPanel.tsx:4`、`frontend/src/components/layout/ScrollArea.tsx:7`。 | 优点：组件边界符合页面领域。缺点：部分页面仍使用本地 mock 状态和静态数据。 | 组件扩展时保持受控组件接口，避免把 API 调用塞入展示组件。 |
| 状态管理 | 认证状态是模块级变量，见 `frontend/src/stores/authStore.ts:10`；UI 状态也是模块级变量，见 `frontend/src/stores/uiStore.ts:1`。 | 优点：实现简单。缺点：不是响应式 store，状态变化不会自动触发 React 重渲染，也没有持久化。 | 建议改为 React Context、Zustand 或 TanStack Query 等方式，至少保证登录态变更后 UI 响应。 |
| API 调用 | 封装在 `frontend/src/api/client.ts:9`，使用 `fetch`；有 token 时添加 Bearer Header，见 `frontend/src/api/client.ts:12`。Auth API 已接入 `requestJson`，见 `frontend/src/api/auth.ts:11`。 | 优点：已有统一 fetch 包装。缺点：token 只存在模块内存，刷新丢失；知识库、文档、聊天、管理 API 多数仍返回本地数据，未统一接入请求封装。 | 新增前端功能时需优先统一 API 层，补齐 401 处理、错误提示、loading 状态和 token 持久化。 |
| 拦截器 | 未使用 axios；`requestJson` 手工处理 Header 和错误，见 `frontend/src/api/client.ts:15`、`frontend/src/api/client.ts:16`。 | 优点：依赖少。缺点：没有全局 401 跳转、重试、超时、取消请求机制。 | 长请求如上传、流式问答需要单独设计 AbortController 和错误恢复。 |
| 样式 | 主题变量在 `frontend/src/styles/theme.css:1`，全局布局样式在 `frontend/src/styles/global.css:1`。 | 优点：视觉主题集中。缺点：未见 CSS Module、Tailwind 或组件级样式隔离。 | 大规模页面扩展时需注意 className 冲突和全局 CSS 膨胀。 |

**评级：⚠️ 警告**  
前端 UI 骨架不错，但路由、真实 API 接入和响应式状态管理仍需补齐。

## 维度 5：基础设施

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 容器化 | 有 `docker-compose.yml`，包含 MySQL、Redis、Qdrant，见 `docker-compose.yml:2`、`docker-compose.yml:21`、`docker-compose.yml:36`；Milvus 依赖 etcd 和 MinIO，并放在 `milvus` profile，见 `docker-compose.yml:51`、`docker-compose.yml:65`、`docker-compose.yml:80`。未找到 Dockerfile。 | 优点：本地依赖服务较完整，Qdrant / Milvus 都有考虑。缺点：应用本身没有镜像构建文件，生产容器化不完整。 | 如果要部署后端和前端，需要补充 Dockerfile、多阶段构建和生产 compose / k8s 配置。 |
| CI/CD | 未找到 `.github/workflows`、`.gitlab-ci.yml` 等 CI 配置；搜索结果仅发现 `node_modules` 内部 `.github`，不属于项目 CI。 | 优点：无。缺点：没有自动测试、构建、安全审计流水线。 | 建议至少增加 lint、后端 pytest、前端 vitest、前端 build、依赖审计几个 stage。 |
| 部署 | 未找到部署平台配置；只有本地启动脚本 `start-dev.cmd` 和 `start-dev.sh`。启动脚本见 `start-dev.cmd:32`。 | 优点：本地开发方便。缺点：生产启动、反向代理、静态资源托管、环境隔离未定义。 | 加新功能前若要上线，应先确定部署目标和环境变量注入方式。 |
| 日志 | 应用层未见显式日志收集；只有 Alembic logging 配置，见 `backend/alembic.ini:6`、`backend/alembic.ini:30`。 | 优点：基础迁移日志配置存在。缺点：业务请求、解析失败、LLM 调用、上传处理没有结构化日志。 | RAG 系统强依赖外部服务，建议记录 request_id、user_id、kb_id、document_id、耗时和错误类型。 |
| 错误追踪 | FastAPI 有统一异常响应，见 `backend/app/core/errors.py:12`；未找到 Sentry、OpenTelemetry 或类似追踪配置。 | 优点：用户可获得 `{code,message}`。缺点：服务端没有异常聚合和告警证据。 | 生产前补充异常上报，尤其是解析、向量检索和 LLM 调用链路。 |
| 环境变量 | `.env.example` 覆盖数据库、Redis、向量库、JWT、文件存储、MinERU、vLLM，见 `.env.example:10`、`.env.example:18`、`.env.example:22`、`.env.example:36`、`.env.example:45`、`.env.example:49`。 | 优点：配置项覆盖面广。缺点：样例中包含弱默认密码和默认 JWT secret，见 `.env.example:14`、`.env.example:36`。 | 生产环境必须强制替换 secret、数据库密码、MinIO 密码和外部 API Key。 |

**评级：⚠️ 警告**  
本地基础设施可跑，但生产容器化、CI/CD、日志追踪基本缺失。

## 维度 6：测试体系

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 测试类型 | 后端有 pytest 测试配置，见 `backend/pyproject.toml:24`；测试文件覆盖 auth、admin、chat、documents、chunking、health、permissions、knowledge_bases 等。前端使用 Vitest + Testing Library + JSDOM，见 `frontend/vitest.config.ts:4`。 | 优点：前后端都有基础测试。缺点：多数是 API / 组件行为测试，未见真正 E2E、数据库集成测试和外部服务集成测试。 | 新增功能建议同步写后端 API 测试和前端组件/交互测试；真实 DB 接入后补集成测试。 |
| 覆盖率 | 未找到 coverage 报告或 coverage 配置，无法从仓库内容计算覆盖率。README 只记录历史验证结果：后端 `28 passed`、前端 `9 passed`，见 `readme.md:25`。 | 优点：至少有已记录的通过结果。缺点：不是本次实时运行结果，不能证明当前测试状态；覆盖率不可量化。 | 建议加入 `pytest --cov` 和 Vitest coverage，并在 CI 中输出报告。 |
| 命令 | 前端测试命令是 `npm run test`，见 `frontend/package.json:1`；后端 pytest 通过 `testpaths = ["tests"]` 发现测试，见 `backend/pyproject.toml:25`。Lint 方面后端配置 Ruff 行宽，见 `backend/pyproject.toml:29`，但未找到实际 lint 脚本。 | 优点：测试入口基本可推断。缺点：lint、format 命令缺少统一脚本。 | 增加 `lint`、`format`、`test:coverage`，并写入 README。 |
| Mock 策略 | 后端测试通过 autouse fixture 重置内存 store，见 `backend/tests/conftest.py:8`；外部 LLM / Embedding 默认实现返回固定值，见 `backend/app/clients/llm_client.py:12`、`backend/app/clients/embedding_client.py:17`。前端测试直接渲染组件，如 `frontend/tests/chat.test.tsx:8`。 | 优点：测试隔离简单、速度快。缺点：内存 mock 掩盖数据库、并发、事务、外部服务失败等问题。 | 接入真实 DB、对象存储、向量库后，需要用测试容器或可控 fake 替代全局字典。 |
| 未测试模块 | 从仓库内容看，外部客户端、真实向量库 SDK、Redis 缓存、部署脚本、CI 均无直接测试证据；前端 API mock 层也未见统一测试。 | 优点：核心页面和接口已有起步测试。缺点：最关键的 RAG 真实链路目前缺测试证据。 | 增加「上传文档 → 解析切块 → 检索 → 生成回答 → 引用反馈」端到端测试。 |

**评级：⚠️ 警告**  
测试体系已有骨架，但覆盖率未知，且真实基础设施和 RAG 链路没有被有效验证。

## 维度 7：业务逻辑

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 核心流程 | 业务目标是企业 RAG 知识库 MVP，文档记录为「上传文档 → 解析切块 → 提问 → 返回引用回答」，见 `docs/specs/rag-fullstack-mvp-spec.md:89`。代码中上传在 `backend/app/services/document_service.py:31`，处理在 `backend/app/services/document_service.py:85`，问答在 `backend/app/services/rag_service.py:92`。 | 优点：端到端流程在代码和文档中都有对应。缺点：问答和引用当前是固定模拟内容，不是真实检索生成。 | 新增业务功能时不要只接 UI；需检查是否穿透到持久化、权限、解析、向量、问答全链路。 |
| 文档处理 | PDF / 图片选择 `MineruParser`，其他使用 `OfficeParser`，见 `backend/app/services/document_service.py:124`；MinerU parser 当前只返回模拟文本，见 `backend/app/parsers/mineru_parser.py:4`；Office parser 直接按文本读取文件，见 `backend/app/parsers/office_parser.py:6`。 | 优点：解析器接口已分离。缺点：`python-docx` 依赖存在但 Office parser 未真正解析 docx 结构；MinerU API 未真实调用。 | 做真实文档解析时需要处理编码、图片、表格、页码、标题层级和失败重试。 |
| 切块 | 使用 `MarkdownChunker().split(...)`，见 `backend/app/services/document_service.py:97`；配置中有 chunk size 和 overlap，见 `backend/app/core/config.py:44`。 | 优点：切块边界已抽象。缺点：当前没有看到切块入向量库的真实调用，`vector_id` 是模拟值，见 `backend/app/services/document_service.py:110`。 | 新增检索功能时必须把 chunk 与 embedding、vector_id、metadata、权限过滤绑定起来。 |
| 领域状态 | 文档状态：`PENDING`、`PROCESSING`、`PARSED`、`FAILED`，见 `backend/app/models/document.py:11`；消息状态：`PENDING`、`COMPLETED`、`FAILED`，见 `backend/app/models/chat.py:16`；反馈状态：`LIKE`、`DISLIKE`，见 `backend/app/models/feedback.py:11`。 | 优点：状态枚举清楚。缺点：当前文档处理是同步函数，后台队列只是直接调用，见 `backend/app/workers/document_worker.py:7`。 | 如果引入 Celery / RQ / FastAPI BackgroundTasks，需要定义幂等、重试、取消和失败恢复。 |
| 定时任务 | 未找到定时任务配置或调度器；`workers` 目录只有同步封装，见 `backend/app/workers/document_worker.py:7`。 | 优点：暂无复杂后台任务。缺点：文档处理、向量重建、清理过期文件都没有调度机制。 | 若新增批处理或重建索引功能，需要设计任务表、状态追踪和失败告警。 |
| 外部依赖 | 配置声明 MinERU、vLLM embedding、reranker、LLM，见 `backend/app/core/config.py:32`、`backend/app/core/config.py:36`、`backend/app/core/config.py:38`、`backend/app/core/config.py:40`；向量库支持 Qdrant / Milvus，见 `backend/app/core/config.py:17`。 | 优点：外部 RAG 服务配置齐全。缺点：当前 client 默认实现仍是本地 mock，见 `backend/app/clients/llm_client.py:12`、`backend/app/clients/embedding_client.py:17`。 | 接外部 API 时需补超时、重试、鉴权、限流、熔断、错误映射和可观测性。 |

**评级：⚠️ 警告**  
业务流程设计完整，但真实 RAG 能力尚未接通，当前更接近可交互 MVP 骨架。

## 维度 8：代码健康

| 子项 | 现状 | 优劣分析 | 二次开发注意点 |
|---|---|---|---|
| 技术债务标记 | 搜索 `TODO` / `FIXME` / `HACK`，业务代码未发现相关标记；命中项来自 `.claude/skills`，不属于项目业务代码。 | 优点：业务代码没有显式遗留标记。缺点：无 TODO 不代表无债务，当前主要债务是内存存储、mock RAG、无迁移。 | 建议把已知缺口转为 issue 或技术债文档，避免隐藏债务。 |
| 代码风格 | 后端配置 Ruff 行宽 100，见 `backend/pyproject.toml:29`；前端未找到 ESLint / Prettier / Biome 配置或 lint 脚本，`frontend/package.json:1` 也没有 lint。 | 优点：Python 至少有 Ruff 配置起点。缺点：前端格式化和 lint 不受控，后端也缺命令入口。 | 补齐前端 ESLint + Prettier 或 Biome；后端补 `ruff check` / `ruff format` 文档和 CI。 |
| 安全依赖 | 后端依赖包含 `python-jose`、`passlib[bcrypt]`，见 `backend/pyproject.toml:13`、`backend/pyproject.toml:14`；但代码自写 token 和 SHA-256 密码哈希，见 `backend/app/core/security.py:10`、`backend/app/core/security.py:28`。前端依赖使用 `latest`，见 `frontend/package.json:1`。 | 优点：安全库依赖已列出。缺点：没有本地漏洞审计报告；Python 无 lock 文件，前端 `latest` 增加供应链漂移风险；自写认证实现风险较高。 | 需要运行 `pip-audit` / `npm audit` 或 CI 依赖扫描才能确认已知漏洞；生产前替换自写密码和 token 逻辑。 |
| 重复代码 | API 层存在多处 `to_read` / `to_figma_*` 转换函数，例如 `backend/app/api/v1/knowledge_bases.py:17`、`backend/app/api/v1/documents.py:50`、`backend/app/api/v1/chat.py:33`。 | 优点：转换逻辑局部清晰。缺点：Figma 兼容字段、前后端字段重复导致维护成本增加。 | 可抽取 mapper 层或统一 schema，逐步消除 `owner_id` / `ownerId`、`session_id` / `sessionId` 等重复字段。 |
| Mock 与生产边界 | Qdrant adapter 实际是内存实现并别名为 `QdrantAdapter`，见 `backend/app/vector_stores/qdrant_store.py:4`、`backend/app/vector_stores/qdrant_store.py:26`；RAG 回答固定，见 `backend/app/services/rag_service.py:107`。 | 优点：便于测试和 MVP 演示。缺点：类名容易误导开发者，以为已接入真实 Qdrant / LLM。 | 建议明确命名 `InMemory...` 与真实实现边界，并通过配置选择 adapter。 |
| 存储风险 | 上传文件会写入 `storage/files`，见 `backend/app/services/document_service.py:33`、`backend/app/services/document_service.py:40`；仓库中已存在大量 `backend/storage/files` 文件。 | 优点：本地预览方便。缺点：上传产物进入项目目录，若纳入版本管理会污染仓库并可能泄露资料。 | 应将 `storage/` 加入忽略规则，生产改用对象存储或挂载卷。 |

**评级：❌ 危险**  
最大健康风险不是代码样式，而是 mock / 内存实现与生产命名混在一起，容易误判成熟度。

## 总体总结

- **项目成熟度：45 / 100。** 该项目具备企业 RAG MVP 的前后端骨架、接口分层、页面雏形、配置样例和基础测试，但数据持久化、真实 RAG 调用、迁移、CI/CD、日志追踪、安全认证都还没有达到生产标准。
- **风险 TOP 3：**
  - **数据不持久化：** 用户、知识库、文档、会话、反馈主要在内存字典中，重启即丢，见 `backend/app/services/auth_service.py:9`。
  - **认证安全不足：** 密码使用固定 salt 的 SHA-256，自定义 token 非标准 JWT，见 `backend/app/core/security.py:10`。
  - **真实 RAG 未接通：** LLM、Embedding、MinerU、Qdrant 当前多为 mock / 内存实现，见 `backend/app/clients/llm_client.py:12`、`backend/app/vector_stores/qdrant_store.py:26`。
- **如果新增「用户反馈功能」最需要注意：**
  - 仓库已有反馈模型和接口雏形，见 `backend/app/models/feedback.py:16`、`backend/app/api/v1/feedback.py:11`，但目前仍是内存存储。
  - 需要先决定反馈是否落库、是否允许重复反馈、是否支持修改 / 取消、是否只允许反馈自己的 assistant message。
  - 前端 `FeedbackButtons` 当前主要是本地状态，需接入 API、处理登录态、错误提示和刷新后的状态恢复。
  - 管理端问题记录依赖反馈聚合，见 `backend/app/services/rag_service.py:152`，新增字段时要同步 admin 列表和权限校验。
