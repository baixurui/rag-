# 企业级 RAG 知识库系统全栈 MVP Plan

## 架构概览

系统采用前后端分离架构。前端负责登录注册、Dashboard、知识库管理、文档预览、切块预览、智能问答和引用展示；后端负责认证鉴权、业务 API、文档处理、RAG 编排、会话记录、反馈记录和管理员数据视图；基础设施提供关系型存储、缓存、任务状态和向量检索能力；外部模型服务由 AutoDL 上的 vLLM 和 MinERU 官方 API 提供。

后端使用 FastAPI 作为统一 API 服务。所有受保护接口通过 JWT 鉴权，并在服务层统一执行角色与资源归属校验。管理员角色拥有全局读取与管理视角，普通用户只允许访问自己创建的知识库、文档、会话、消息、引用和反馈。

文档处理采用异步流水线。用户上传文件后，后端先保存原文件和数据库记录，再按文件类型进入解析流程。PDF 和图片优先调用 MinERU 官方 API 获取结构化文本；Word 等办公文档由本地解析器提取文本；解析结果统一转换为 Markdown 或纯文本，再进行语义切块、上下文前缀注入、向量化和向量库写入。前端通过处理状态接口观察进度。

RAG 问答采用“召回 → 重排 → 生成 → 引用保存 → 流式返回”的流程。后端调用 AutoDL vLLM 暴露的 bge-m3 embedding 服务生成查询向量，调用向量库召回候选切块，调用 bge-reranker-base 服务重排，选取 Top 文本块组装上下文，再调用 qwen2.5-7B 服务生成答案。答案通过 SSE 流式返回，引用来源随消息元数据保存，并在前端右侧引用区展示。

向量库采用适配器架构。MVP 默认使用 Qdrant 完成端到端流程，因为部署轻量、API 简洁、适合快速验证；Milvus 作为可选适配器保留，用于后续对比大规模混合检索性能。业务层只依赖统一接口，不直接绑定某一个向量库 SDK。

前端推荐使用 React + TypeScript + Vite。界面采用浅色企业级主题，布局使用 App Shell：左侧导航、顶部信息区、中间主工作区、右侧上下文抽屉。登录注册页使用左右分栏，左侧展示图片、产品介绍和适度动画；知识库管理页包含知识库列表、文件上传区、文件列表、文件预览和切块预览；智能问答页包含会话区、输入区和右侧引用文本块区。长列表、长对话、文件预览和引用区分别设置独立滚动容器。

## 核心数据结构

### User

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 用户唯一标识 |
| username | string | 登录用户名，唯一 |
| email | string | 邮箱，唯一 |
| password_hash | string | 密码哈希 |
| role | enum | ADMIN 或 USER |
| created_at | datetime | 创建时间 |
| updated_at | datetime | 更新时间 |

### KnowledgeBase

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 知识库唯一标识 |
| owner_id | UUID | 创建人 |
| name | string | 知识库名称 |
| description | string | 知识库描述 |
| visibility | enum | MVP 默认为 PRIVATE |
| document_count | integer | 文档数量统计 |
| created_at | datetime | 创建时间 |
| updated_at | datetime | 更新时间 |

### Document

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 文档唯一标识 |
| kb_id | UUID | 所属知识库 |
| owner_id | UUID | 上传人 |
| filename | string | 原始文件名 |
| content_type | string | 文件 MIME 类型 |
| storage_path | string | 原文件保存路径 |
| parse_status | enum | PENDING、PROCESSING、PARSED、FAILED |
| parse_error | string | 失败原因 |
| parsed_text_path | string | 解析后文本保存路径 |
| chunk_count | integer | 切块数量 |
| created_at | datetime | 上传时间 |
| updated_at | datetime | 更新时间 |

### DocumentChunk

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 切块唯一标识 |
| document_id | UUID | 所属文档 |
| kb_id | UUID | 所属知识库 |
| owner_id | UUID | 所属用户 |
| chunk_index | integer | 文档内序号 |
| title_path | string | 标题层级路径 |
| content | text | 切块正文 |
| context_text | text | 注入文件名和标题路径后的检索文本 |
| token_count | integer | 估算 token 数 |
| vector_id | string | 向量库主键 |
| created_at | datetime | 创建时间 |

### ChatSession

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 会话唯一标识 |
| owner_id | UUID | 会话创建人 |
| title | string | 会话标题 |
| kb_ids | JSON array | 本会话选择的知识库列表 |
| created_at | datetime | 创建时间 |
| updated_at | datetime | 更新时间 |

### ChatMessage

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 消息唯一标识 |
| session_id | UUID | 所属会话 |
| owner_id | UUID | 所属用户 |
| role | enum | USER 或 ASSISTANT |
| content | text | 消息内容 |
| status | enum | PENDING、COMPLETED、FAILED |
| error_message | string | 失败原因 |
| created_at | datetime | 创建时间 |

### Citation

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 引用唯一标识 |
| message_id | UUID | 所属助手消息 |
| document_id | UUID | 来源文档 |
| chunk_id | UUID | 来源切块 |
| document_name | string | 来源文档名快照 |
| snippet | text | 引用文本片段快照 |
| score | float | 重排或检索得分 |
| created_at | datetime | 创建时间 |

### Feedback

| 字段 | 类型 | 说明 |
|------|------|------|
| id | UUID | 反馈唯一标识 |
| message_id | UUID | 被反馈的助手消息 |
| owner_id | UUID | 反馈用户 |
| value | enum | LIKE 或 DISLIKE |
| created_at | datetime | 创建时间 |
| updated_at | datetime | 更新时间 |

## 核心接口

### Auth API

```text
POST /api/auth/register
POST /api/auth/login
GET  /api/auth/me
```

- `register` 创建普通用户账号，返回登录令牌或用户信息。
- `login` 校验账号密码，返回访问令牌。
- `me` 返回当前登录用户信息和角色。

### Dashboard API

```text
GET /api/dashboard/summary
```

- 管理员返回全局知识库、文档、会话和问题统计。
- 普通用户只返回本人范围内统计。

### Knowledge Base API

```text
GET    /api/knowledge-bases
POST   /api/knowledge-bases
GET    /api/knowledge-bases/{kb_id}
PATCH  /api/knowledge-bases/{kb_id}
DELETE /api/knowledge-bases/{kb_id}
```

- 所有接口必须按角色和资源归属过滤。
- 管理员可查看所有知识库，普通用户只查看自己的知识库。

### Document API

```text
GET    /api/knowledge-bases/{kb_id}/documents
POST   /api/knowledge-bases/{kb_id}/documents
GET    /api/documents/{document_id}
DELETE /api/documents/{document_id}
GET    /api/documents/{document_id}/preview
GET    /api/documents/{document_id}/chunks
```

- 上传接口支持批量文件。
- 预览接口返回解析后的文本内容或文件基本信息。
- 切块接口返回文档切块列表和上下文标题路径。

### Chat API

```text
GET  /api/chat/sessions
POST /api/chat/sessions
GET  /api/chat/sessions/{session_id}/messages
POST /api/chat/sessions/{session_id}/messages/stream
```

- `messages/stream` 使用 SSE 返回流式回答事件。
- 流式事件包含开始、文本增量、引用、完成和错误类型。

### Feedback API

```text
PUT /api/messages/{message_id}/feedback
```

- 同一用户对同一助手消息只有一个反馈状态，重复点击更新状态。

### Admin API

```text
GET /api/admin/questions
GET /api/admin/questions/{session_id}
GET /api/admin/documents
GET /api/admin/knowledge-bases
```

- 管理员可查看全局数据。
- 普通用户访问 Admin API 返回拒绝访问。

### DocumentParser 接口

```text
parse(file_path, content_type) -> ParsedDocument
```

- 输入原文件路径和文件类型。
- 输出统一文本、标题结构、页码或段落定位信息。
- PDF 和图片解析器调用 MinERU 官方 API。
- Word 解析器负责办公文档文本抽取。

### Chunker 接口

```text
split(parsed_document, document_metadata) -> list[ChunkCandidate]
```

- 按标题、段落和长度约束切分文本。
- 为每个切块注入文件名、知识库名和标题路径。
- 保留切块序号和来源定位信息。

### EmbeddingClient 接口

```text
embed_texts(texts: list[str]) -> list[EmbeddingVector]
embed_query(query: str) -> EmbeddingVector
```

- 调用 AutoDL 上的 bge-m3 服务。
- 支持批量文本向量化和查询向量化。

### RerankerClient 接口

```text
rerank(query: str, chunks: list[RetrievedChunk]) -> list[RerankedChunk]
```

- 调用 AutoDL 上的 bge-reranker-base 服务。
- 返回按相关性排序的候选切块。

### LLMClient 接口

```text
stream_answer(messages: list[PromptMessage], context: list[RerankedChunk]) -> stream[AnswerDelta]
```

- 调用 AutoDL 上的 qwen2.5-7B 服务。
- 以流式方式返回回答增量。

### VectorStoreAdapter 接口

```text
upsert_chunks(chunks: list[VectorChunk]) -> None
search(query_vector: EmbeddingVector, filters: SearchFilters, top_k: int) -> list[RetrievedChunk]
delete_document(document_id: UUID) -> None
```

- QdrantAdapter 和 MilvusAdapter 实现同一接口。
- 过滤条件必须包含用户权限范围和知识库范围。

## 模块设计

### 基础设施模块

**职责：** 提供本地开发所需的数据库、缓存、向量库和服务配置。  
**对外接口：** `docker compose up` 启动 MySQL、Redis、Qdrant，Milvus 作为可选 profile。  
**依赖：** Docker、环境变量配置文件。  
**覆盖需求：** F22、F23、N5、N6、N7。

### 后端配置与启动模块

**职责：** 管理 FastAPI 应用初始化、环境变量、跨域、异常处理、日志和健康检查。  
**对外接口：** `/health`、统一 API 前缀、统一错误响应。  
**依赖：** 数据库连接、Redis 连接、向量库配置、外部模型服务配置。  
**覆盖需求：** F21、F22、N3、N5、N6。

### 认证与权限模块

**职责：** 用户注册登录、密码哈希、JWT 签发、当前用户解析、角色校验和资源归属校验。  
**对外接口：** Auth API、`get_current_user`、`require_admin`、`assert_resource_access`。  
**依赖：** User 数据表、JWT 配置。  
**覆盖需求：** F1、F2、F3、F4、N1。

### 知识库模块

**职责：** 管理知识库 CRUD、知识库列表过滤、管理员全局视图和普通用户个人视图。  
**对外接口：** Knowledge Base API。  
**依赖：** 认证与权限模块、KnowledgeBase 数据表。  
**覆盖需求：** F3、F4、F5、F6、N1。

### 文档管理模块

**职责：** 文件上传、原文件保存、文件列表、文件删除、文件状态查询、文件预览和切块列表。  
**对外接口：** Document API。  
**依赖：** 知识库模块、文档处理模块、文件存储目录、Document 和 DocumentChunk 数据表。  
**覆盖需求：** F7、F8、F9、F10、N1、N2、N3。

### 文档处理模块

**职责：** 根据文件类型解析内容、统一文本格式、切块、保存切块、调用向量化并写入向量库。  
**对外接口：** `enqueue_document_processing(document_id)`、`process_document(document_id)`。  
**依赖：** DocumentParser、Chunker、EmbeddingClient、VectorStoreAdapter、Redis 或后台任务执行器。  
**覆盖需求：** F8、F9、F10、F21、F23、N2、N3、N7。

### RAG 检索与问答模块

**职责：** 根据会话知识库范围检索切块、重排候选、构造提示词、调用 LLM 流式生成、保存消息和引用。  
**对外接口：** Chat API、RAGService。  
**依赖：** ChatSession、ChatMessage、Citation、EmbeddingClient、RerankerClient、LLMClient、VectorStoreAdapter。  
**覆盖需求：** F11、F12、F13、F14、F15、F16、F21、F23、N1、N3。

### 反馈与日志模块

**职责：** 保存回答反馈、查询会话问题记录、展示引用来源和反馈状态。  
**对外接口：** Feedback API、Admin API 的问题记录接口。  
**依赖：** ChatMessage、Citation、Feedback、认证与权限模块。  
**覆盖需求：** F16、F17、F18、N1。

### 前端应用壳模块

**职责：** 路由、登录态、角色态、布局、导航、主题、全局错误提示和 API 请求封装。  
**对外接口：** 浏览器页面路由和统一 API client。  
**依赖：** Auth API、前端状态管理。  
**覆盖需求：** F1、F2、F19、F20、N3、N4。

### 前端知识库管理模块

**职责：** 知识库列表、知识库表单、文件上传区、文件列表、文件预览、切块预览和处理状态展示。  
**对外接口：** `/knowledge-bases` 页面。  
**依赖：** Knowledge Base API、Document API。  
**覆盖需求：** F5、F6、F7、F8、F9、F10、F19、N2、N4。

### 前端智能问答模块

**职责：** 会话创建、知识库选择、消息列表、回车发送、流式输出、引用右侧区和反馈交互。  
**对外接口：** `/chat` 页面。  
**依赖：** Chat API、Feedback API、SSE 客户端。  
**覆盖需求：** F11、F12、F13、F14、F15、F16、F17、F19、N3、N4。

### 前端管理员视图模块

**职责：** 管理员查看全局知识库、文档、问题记录、回答、引用和反馈状态。  
**对外接口：** `/admin/questions`、`/admin/knowledge-bases` 页面或 Dashboard 管理区。  
**依赖：** Admin API。  
**覆盖需求：** F3、F18、AC18、N1。

## 模块交互

### 注册登录流程

```text
用户提交注册/登录表单
→ 前端调用 Auth API
→ 后端校验用户与密码
→ 后端返回 JWT 和用户角色
→ 前端保存登录态
→ 前端按角色展示导航和页面入口
```

### 知识库与文档处理流程

```text
用户创建知识库
→ 前端调用 Knowledge Base API
→ 后端校验用户身份并保存知识库
→ 用户上传文件
→ 后端保存原文件和 Document 记录，状态为 PENDING
→ 后端启动文档处理任务，状态变为 PROCESSING
→ Parser 解析原文件为统一文本
→ Chunker 生成切块和上下文文本
→ EmbeddingClient 调用 bge-m3 生成向量
→ VectorStoreAdapter 写入 Qdrant 或 Milvus
→ 后端保存 DocumentChunk 并将状态改为 PARSED
→ 前端刷新文件列表、预览内容和切块列表
```

### 文档处理失败流程

```text
解析器、模型服务或向量库任一环节失败
→ 后端捕获异常并记录失败原因
→ Document 状态改为 FAILED
→ 前端文件列表展示失败状态和原因
→ 用户可删除文件或重新上传
```

### 智能问答流程

```text
用户选择知识库并输入问题
→ 前端创建或复用 ChatSession
→ 前端调用 SSE 问答接口
→ 后端保存用户消息
→ 后端校验会话和知识库访问权限
→ EmbeddingClient 生成查询向量
→ VectorStoreAdapter 按用户和知识库过滤召回切块
→ RerankerClient 对候选切块重排
→ RAGService 构造带引用上下文的提示词
→ LLMClient 调用 qwen2.5-7B 流式生成
→ 后端边接收边通过 SSE 转发文本增量
→ 后端保存助手消息和 Citation 记录
→ 前端更新消息内容并在右侧展示引用文本块
```

### 反馈与管理员查看流程

```text
用户点击赞或踩
→ 前端调用 Feedback API
→ 后端校验消息访问权限并保存反馈
→ 普通用户再次查看会话时看到自己的反馈状态
→ 管理员进入问题记录视图
→ 后端返回全局问题、回答、引用和反馈状态
```

## 文件组织

```text
my-rag/
├── docker-compose.yml — 本地 MySQL、Redis、Qdrant、Milvus 可选 profile
├── .env.example — 后端、前端、数据库、向量库、外部模型服务配置示例
├── docs/
│   └── specs/
│       ├── rag-fullstack-mvp-spec.md — 已批准需求规格
│       ├── rag-fullstack-mvp-plan.md — 技术设计
│       ├── rag-fullstack-mvp-task.md — 任务拆解
│       └── rag-fullstack-mvp-checklist.md — 验收清单
├── backend/
│   ├── pyproject.toml — Python 项目依赖与工具配置
│   ├── alembic.ini — 数据库迁移配置
│   ├── app/
│   │   ├── main.py — FastAPI 应用入口
│   │   ├── api/
│   │   │   ├── deps.py — 当前用户、权限、数据库依赖
│   │   │   └── v1/
│   │   │       ├── auth.py — 登录注册接口
│   │   │       ├── dashboard.py — 首页统计接口
│   │   │       ├── knowledge_bases.py — 知识库接口
│   │   │       ├── documents.py — 文档上传、列表、预览、切块接口
│   │   │       ├── chat.py — 会话和流式问答接口
│   │   │       ├── feedback.py — 回答反馈接口
│   │   │       └── admin.py — 管理员查询接口
│   │   ├── core/
│   │   │   ├── config.py — 环境变量配置
│   │   │   ├── security.py — 密码哈希和 JWT
│   │   │   └── errors.py — 统一异常和错误响应
│   │   ├── db/
│   │   │   ├── session.py — 数据库连接
│   │   │   └── base.py — ORM 基类
│   │   ├── models/
│   │   │   ├── user.py — 用户模型
│   │   │   ├── knowledge_base.py — 知识库模型
│   │   │   ├── document.py — 文档与切块模型
│   │   │   ├── chat.py — 会话、消息、引用模型
│   │   │   └── feedback.py — 反馈模型
│   │   ├── schemas/
│   │   │   ├── auth.py — 认证请求响应结构
│   │   │   ├── knowledge_base.py — 知识库请求响应结构
│   │   │   ├── document.py — 文档请求响应结构
│   │   │   ├── chat.py — 聊天请求响应结构
│   │   │   └── admin.py — 管理视图响应结构
│   │   ├── services/
│   │   │   ├── auth_service.py — 认证业务
│   │   │   ├── permission_service.py — 资源访问校验
│   │   │   ├── dashboard_service.py — 首页统计业务
│   │   │   ├── knowledge_base_service.py — 知识库业务
│   │   │   ├── document_service.py — 文档业务
│   │   │   ├── document_processing_service.py — 文档处理流水线
│   │   │   ├── rag_service.py — RAG 问答编排
│   │   │   └── admin_service.py — 管理员查询业务
│   │   ├── parsers/
│   │   │   ├── base.py — DocumentParser 接口
│   │   │   ├── mineru_parser.py — PDF 和图片解析器
│   │   │   └── office_parser.py — Word 文档解析器
│   │   ├── chunking/
│   │   │   └── markdown_chunker.py — 标题和段落语义切块
│   │   ├── clients/
│   │   │   ├── embedding_client.py — bge-m3 调用客户端
│   │   │   ├── reranker_client.py — bge-reranker-base 调用客户端
│   │   │   ├── llm_client.py — qwen2.5-7B 流式调用客户端
│   │   │   └── mineru_client.py — MinERU API 调用客户端
│   │   ├── vector_stores/
│   │   │   ├── base.py — VectorStoreAdapter 接口
│   │   │   ├── qdrant_store.py — Qdrant 适配器
│   │   │   └── milvus_store.py — Milvus 适配器
│   │   └── workers/
│   │       └── document_worker.py — 文档处理后台任务入口
│   └── tests/
│       ├── test_auth.py — 认证与角色测试
│       ├── test_permissions.py — 权限隔离测试
│       ├── test_documents.py — 文档上传与状态测试
│       ├── test_chunking.py — 切块测试
│       └── test_chat.py — 问答与引用测试
└── frontend/
    ├── package.json — 前端依赖与脚本
    ├── index.html — Vite HTML 入口
    ├── src/
    │   ├── main.tsx — React 应用入口
    │   ├── app/
    │   │   ├── router.tsx — 页面路由
    │   │   ├── providers.tsx — 全局 Provider
    │   │   └── layout.tsx — 应用壳布局
    │   ├── api/
    │   │   ├── client.ts — HTTP 客户端
    │   │   ├── auth.ts — 认证 API
    │   │   ├── knowledgeBases.ts — 知识库 API
    │   │   ├── documents.ts — 文档 API
    │   │   ├── chat.ts — 聊天 API 和 SSE
    │   │   └── admin.ts — 管理员 API
    │   ├── pages/
    │   │   ├── LoginPage.tsx — 登录页
    │   │   ├── RegisterPage.tsx — 注册页
    │   │   ├── DashboardPage.tsx — 首页
    │   │   ├── KnowledgeBasePage.tsx — 知识库管理页
    │   │   ├── ChatPage.tsx — 智能问答页
    │   │   └── AdminQuestionsPage.tsx — 管理员问题记录页
    │   ├── components/
    │   │   ├── auth/ — 登录注册展示组件
    │   │   ├── dashboard/ — 首页统计卡片组件
    │   │   ├── knowledge-base/ — 知识库、上传、文件、预览、切块组件
    │   │   ├── chat/ — 消息列表、输入框、引用区、反馈组件
    │   │   └── layout/ — 导航、顶部栏、滚动容器组件
    │   ├── stores/
    │   │   ├── authStore.ts — 登录态和用户角色
    │   │   └── uiStore.ts — UI 状态
    │   ├── styles/
    │   │   ├── theme.css — 浅色企业级主题变量
    │   │   └── global.css — 全局布局和滚动规则
    │   └── types/
    │       ├── auth.ts — 认证类型
    │       ├── knowledgeBase.ts — 知识库类型
    │       ├── document.ts — 文档类型
    │       └── chat.ts — 聊天类型
    └── tests/
        ├── auth.test.tsx — 登录注册页面测试
        ├── permissions.test.tsx — 角色导航测试
        ├── knowledge-base.test.tsx — 知识库页面测试
        └── chat.test.tsx — 流式问答交互测试
```

## 技术决策

| 决策点 | 选择 | 理由 |
|--------|------|------|
| 后端框架 | FastAPI | 符合用户要求，适合异步 API、SSE、OpenAPI 文档和 Python RAG 生态 |
| 前端框架 | React + TypeScript + Vite | 适合快速构建企业级交互界面，生态成熟，便于实现流式问答和复杂布局 |
| 认证方式 | JWT + 密码哈希 | MVP 简洁可验证，适合前后端分离，后续可扩展单点登录 |
| 角色模型 | ADMIN 与 USER 两级角色 | 与用户要求一致，避免一期引入复杂组织权限 |
| 主数据库 | MySQL | 用户明确可使用 Docker 安装，适合关系型业务数据和管理员查询 |
| 缓存与任务状态 | Redis | 适合缓存、后台任务协调和后续队列扩展 |
| 文档原文件存储 | 本地文件目录 | MVP 部署简单，后续可替换为对象存储 |
| PDF/图片解析 | MinERU 官方 API | 符合用户要求，能处理版面、表格、图片类文档解析 |
| Word 解析 | 本地办公文档解析 | Word 文件无需强依赖外部 OCR 服务，可降低成本和延迟 |
| 切块策略 | Markdown 标题优先 + 段落边界 + 上下文前缀 | 能兼顾章节语义、表格完整性和检索上下文 |
| Embedding 模型 | bge-m3 外部服务 | 符合用户部署方案，支持高质量中文语义检索 |
| Reranker 模型 | bge-reranker-base 外部服务 | 通过交叉重排提升召回结果精度 |
| LLM 模型 | qwen2.5-7B 外部服务 | 符合用户部署方案，适合中文企业问答 MVP |
| 模型服务调用 | OpenAI 兼容优先，普通 HTTP 兼容兜底 | vLLM 常见部署方式兼容 OpenAI API，保留自定义接口适配能力 |
| 默认向量库 | Qdrant | MVP 部署轻量、API 简洁、适合快速完成端到端流程 |
| 可选向量库 | Milvus | 适合后续大规模性能对比，通过适配器保留切换能力 |
| 流式输出 | SSE | 与 FastAPI 和浏览器兼容好，满足问答流式体验，复杂度低于 WebSocket |
| 前端布局 | App Shell + 独立滚动区 | 满足企业级页面稳定性，避免对话、列表、引用内容互相影响 |
| 错误处理 | 后端统一错误响应 + 前端 toast/inline 状态 | 保障外部服务失败、解析失败和权限拒绝时可观察 |
| 测试策略 | 后端 pytest + 前端组件/交互测试 | 覆盖权限、文档处理、切块、问答、引用和关键 UI 行为 |

## Spec 覆盖映射

| Spec 需求 | 架构归属 |
|-----------|----------|
| F1-F4 | 认证与权限模块、前端应用壳模块 |
| F5 | Dashboard API、Dashboard 页面 |
| F6-F10 | 知识库模块、文档管理模块、文档处理模块、知识库管理页面 |
| F11-F17 | RAG 检索与问答模块、反馈与日志模块、智能问答页面 |
| F18 | 管理员视图模块、Admin API |
| F19-F20 | 前端应用壳、登录注册页、全局主题和滚动容器 |
| F21 | 模型客户端、统一错误处理、RAG 服务、文档处理服务 |
| F22-F23 | Docker 基础设施、VectorStoreAdapter、Qdrant/Milvus 适配器 |
| N1 | 权限服务、接口依赖、向量检索过滤条件 |
| N2-N3 | 文档状态模型、统一错误响应、前端状态展示 |
| N4 | 前端布局、主题、动画和滚动策略 |
| N5-N7 | 配置模块、适配器边界、本地验证脚本和测试 |
