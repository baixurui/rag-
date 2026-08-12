# AutoDL 准生产部署优化设计

## 背景

项目分析报告指出，当前系统具备企业 RAG 知识库 MVP 骨架，但距离准生产仍有明显差距：业务数据持久化、认证安全、真实 RAG 链路、部署工程化和验证体系都需要补强。

用户选择路线 C「准生产优先」，并进一步确认部署目标为 AutoDL 算力云。目标环境为 PyTorch 2.5.1、Python 3.12、Ubuntu 22.04、CUDA 12.4。部署方式采用 AutoDL 自带端口映射，默认所有服务运行在同一台 AutoDL，但必须通过配置允许后续拆分。

## 目标

- 在 AutoDL 上形成可复现的准生产部署路径。
- 默认支持单机同机部署：前端、后端、MySQL、Redis、Qdrant、LLM、Embedding、Reranker 均运行在同一台 AutoDL。
- 保留可拆分能力：数据库、向量库和模型服务地址全部通过环境变量配置。
- 优先补齐部署工程化，同时不绕开数据持久化和安全底线。
- 明确 mock 与 real 模式边界，避免真实部署时静默返回模拟回答。
- 通过验证命令证明本地测试、镜像配置、服务健康检查和 AutoDL 部署步骤可执行。

## 非目标

- 不在第一阶段强行把 GPU 模型服务全部容器化。
- 不在第一阶段引入 Nginx 统一入口。
- 不在第一阶段完成 Kubernetes、自动扩缩容或多机高可用。
- 不在第一阶段完成完整企业级审计、租户体系或精细化权限模型。
- 不要求真实 RAG 在第一阶段一次性全部完成，但必须先建立清晰配置边界和失败行为。

## 总体方案

采用「应用 Compose + 模型脚本」方案。

应用侧使用 `docker-compose.autodl.yml` 管理前端、后端、MySQL、Redis 和 Qdrant。GPU 模型侧使用 AutoDL 原生 Python / CUDA 环境，通过脚本启动 LLM、Embedding 和 Reranker 服务。

这个方案避免了 GPU 服务容器化带来的 CUDA 镜像兼容风险，同时让前后端和基础设施保持标准化部署。后续如果模型脚本稳定，再评估是否把模型服务迁入 Docker Compose profile。

## AutoDL 部署架构

### 服务分层

| 层级 | 服务 | 管理方式 | 默认端口 | 说明 |
|---|---|---|---|---|
| 前端 | React / Vite 或静态服务 | Docker Compose | 5173 | 通过 AutoDL 端口映射访问 |
| 后端 | FastAPI | Docker Compose | 8010 | 暴露 API 和健康检查 |
| 数据库 | MySQL | Docker Compose | 3306 | 默认仅同机访问，不建议公网暴露 |
| 缓存 | Redis | Docker Compose | 6379 | 默认仅同机访问 |
| 向量库 | Qdrant | Docker Compose | 6333 / 6334 | 默认同机访问，可按需映射 |
| 模型 | LLM / vLLM | 脚本 | 8000 | 使用 AutoDL GPU 环境启动 |
| 模型 | Embedding | 脚本 | 8001 | 默认模型为 bge-m3 |
| 模型 | Reranker | 脚本 | 8002 | 默认模型为 bge-reranker-base |

### 默认同机，允许拆分

所有内部地址都由 `.env.autodl` 提供，不在代码或 Compose 文件中写死。

- `DATABASE_URL` 控制 MySQL 连接。
- `REDIS_URL` 控制 Redis 连接。
- `QDRANT_URL` 控制 Qdrant 地址。
- `VLLM_LLM_BASE_URL` 控制 LLM 服务地址。
- `VLLM_EMBEDDING_BASE_URL` 控制 Embedding 服务地址。
- `VLLM_RERANKER_BASE_URL` 控制 Reranker 服务地址。

默认值指向同机服务。拆分部署时，只需要替换对应环境变量。

## 部署文件设计

### 新增文件

| 文件 | 作用 |
|---|---|
| `docker-compose.autodl.yml` | 编排前端、后端、MySQL、Redis、Qdrant |
| `.env.autodl.example` | AutoDL 专用环境变量样例 |
| `scripts/autodl/start-model-services.sh` | 启动 LLM、Embedding、Reranker 模型服务 |
| `scripts/autodl/check-services.sh` | 检查应用、基础设施和模型服务可用性 |
| `docs/deploy/autodl.md` | AutoDL 部署说明、端口映射、启动顺序和故障排查 |

### 配置项设计

新增或规范以下配置项：

```env
APP_ENV=production
BACKEND_PORT=8010
FRONTEND_PORT=5173
DATABASE_URL=mysql+pymysql://my_rag:<password>@mysql:3306/my_rag
REDIS_URL=redis://redis:6379/0
QDRANT_URL=http://qdrant:6333
RAG_MODE=real
VECTOR_STORE_MODE=qdrant
RERANK_ENABLED=true
VLLM_LLM_BASE_URL=http://127.0.0.1:8000
VLLM_EMBEDDING_BASE_URL=http://127.0.0.1:8001
VLLM_RERANKER_BASE_URL=http://127.0.0.1:8002
FILE_STORAGE_DIR=/data/my-rag/storage/files
PARSED_STORAGE_DIR=/data/my-rag/storage/parsed
```

`RAG_MODE=mock` 仅用于本地开发和测试。AutoDL 准生产部署默认使用 `RAG_MODE=real`。如果真实模型或向量库不可用，后端必须返回明确错误，不能降级为模拟回答。

## 数据持久化设计

AutoDL 数据默认写入持久化数据盘目录，例如 `/root/autodl-tmp/my-rag`。实际路径由 `.env.autodl` 控制。

建议目录结构：

```text
/root/autodl-tmp/my-rag/
├── mysql/              # MySQL 数据卷
├── redis/              # Redis 数据卷
├── qdrant/             # Qdrant 数据卷
├── storage/
│   ├── files/          # 上传原始文件
│   └── parsed/         # 解析结果
└── logs/               # 应用和脚本日志
```

MySQL、Qdrant、上传文件和解析结果都必须持久化。这样实例重启后，用户、知识库、文档、切块、会话和引用仍可恢复。

## 真实 RAG 接入边界

### 第一阶段

第一阶段不要求完整实现真实 RAG，但必须完成以下边界：

- 后端配置中明确 `RAG_MODE=mock|real`。
- 向量存储配置中明确 `VECTOR_STORE_MODE=memory|qdrant`。
- 健康检查能报告 LLM、Embedding、Reranker 和 Qdrant 是否可访问。
- real 模式下，模型服务不可用时返回明确错误。
- mock 模式和 real 模式的代码路径、日志和错误信息清晰区分。

### 第二阶段

第二阶段接通真实 RAG 主链路：

1. 文档切块后调用 Embedding 服务生成向量。
2. 向量写入 Qdrant collection。
3. metadata 包含 `owner_id`、`kb_id`、`document_id`、`chunk_id`。
4. 聊天时按当前用户和知识库过滤召回。
5. 可选调用 Reranker 重新排序。
6. 将召回 chunk 注入 LLM prompt。
7. Citation 指向真实 `DocumentChunk`，不再写死「知识库引用」。

## 安全底线设计

### 认证

- 密码哈希从固定 salt SHA-256 替换为 `passlib[bcrypt]` 或 Argon2。
- 使用 `python-jose` 生成标准 JWT。
- JWT 至少包含 `sub`、`exp`、`iat`，可选包含 `role`。
- 过期或非法 token 返回 `401`。
- 权限不足返回 `403`。

### Secret 校验

生产模式下，如果出现以下弱默认配置，应启动失败或健康检查失败：

- `JWT_SECRET_KEY=change-me-in-local-env`
- MySQL 默认弱密码
- MinIO 默认弱密码（如果启用）
- 外部模型 API Key 占位值（如果配置要求鉴权）

### 前端登录态

- token 持久化到 `localStorage` 或等价机制。
- 前端统一处理 `401`：清除登录态并提示重新登录。
- 前端统一处理 `403`：展示无权限提示。
- AutoDL 端口映射后的前端公网地址必须写入 `CORS_ORIGINS`。

## 启动流程

推荐启动顺序：

1. 复制 `.env.autodl.example` 为 `.env.autodl`。
2. 修改密码、secret、AutoDL 端口映射地址和数据盘路径。
3. 启动基础设施和应用：

   ```bash
   docker compose -f docker-compose.autodl.yml --env-file .env.autodl up -d
   ```

4. 执行数据库迁移：

   ```bash
   docker compose -f docker-compose.autodl.yml --env-file .env.autodl exec backend alembic upgrade head
   ```

5. 启动模型服务：

   ```bash
   bash scripts/autodl/start-model-services.sh
   ```

6. 检查服务状态：

   ```bash
   bash scripts/autodl/check-services.sh
   ```

## 验证标准

### 本地验证

- 后端测试：

  ```bash
  cd backend && python -m pytest
  ```

- 前端测试和构建：

  ```bash
  cd frontend && npm run test && npm run build
  ```

### 部署验证

- Compose 配置可解析：

  ```bash
  docker compose -f docker-compose.autodl.yml --env-file .env.autodl config
  ```

- 服务可启动：

  ```bash
  docker compose -f docker-compose.autodl.yml --env-file .env.autodl up -d
  ```

- 健康检查通过：

  ```bash
  bash scripts/autodl/check-services.sh
  ```

### 迁移验证

- 新环境执行 `alembic upgrade head` 成功。
- 首次部署后可以注册、登录、创建知识库、上传文档。
- 重启后，用户、知识库、文档和会话仍可查询。

### RAG 模式验证

- `RAG_MODE=mock`：无模型服务也能完成基础 API 测试。
- `RAG_MODE=real`：模型服务未启动时返回明确错误。
- `RAG_MODE=real`：模型服务启动后，可以完成 embedding、检索和回答。

### 安全验证

- 生产模式下弱 secret 会导致启动失败或健康检查失败。
- 过期或非法 token 返回 `401`。
- 普通用户不能访问其他用户的知识库、文档、会话和反馈。

## 分阶段实施建议

### 阶段 1：部署工程地基

- 新增 AutoDL Compose、环境变量样例和部署文档。
- 新增健康检查脚本。
- 固化数据盘挂载策略。
- 明确 mock / real 模式配置。

### 阶段 2：安全认证升级

- 替换密码哈希。
- 切换标准 JWT。
- 增加生产 secret 校验。
- 前端补登录态持久化和 401 / 403 处理。

### 阶段 3：真实 RAG 链路

- 接通 Embedding、Qdrant、Reranker 和 LLM。
- Citation 指向真实 chunk。
- 增加 real 模式集成验证。

### 阶段 4：CI/CD 与交付补强

- 增加后端测试、前端测试、前端构建流水线。
- 增加基础依赖审计。
- 补充部署失败排查说明。

## 风险与应对

| 风险 | 应对 |
|---|---|
| AutoDL GPU 服务容器化兼容风险高 | 第一阶段使用脚本启动模型服务，不强制容器化 |
| 端口映射地址经常变化 | 所有外部访问地址通过 `.env.autodl` 配置 |
| 数据盘路径不一致 | 在 `.env.autodl.example` 和部署文档中集中说明 |
| real 模式服务未启动却返回 mock 结果 | real 模式下失败即报错，不允许静默降级 |
| 生产弱 secret 被误用 | 启动或健康检查阶段强制校验 |
| Qdrant 召回跨用户 | metadata 必须包含权限字段，检索必须按 `owner_id` 和 `kb_id` 过滤 |

## 用户确认的关键决策

- 目标环境：AutoDL，PyTorch 2.5.1、Python 3.12、Ubuntu 22.04、CUDA 12.4。
- 部署形态：默认同机，但必须允许拆分。
- 访问方式：使用 AutoDL 自带端口映射，分别暴露前端、后端和模型服务端口。
- 数据策略：按「全部放 AutoDL 数据盘目录」设计。
- 落地方案：采用「应用 Compose + 模型脚本」。
- RAG 节奏：先建立配置边界和健康检查，再接完整真实链路。
- 安全要求：准生产必须修复明显认证和 secret 风险。
