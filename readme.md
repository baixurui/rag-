# my-rag

企业级 RAG 知识库问答系统。项目包含 FastAPI 后端、React 前端、文档异步入库管线、V4+ 混合检索、流式问答、引用返回、权限管理、后台管理、审计日志和离线评估脚本。

系统的核心链路是：上传文档 -> 解析文本/表格/图片 -> V4+ 父子切块 -> BGE-M3 向量化 -> Qdrant 索引 -> Query Rewrite -> 向量召回 + BM25 关键词召回 -> RRF 融合 -> BGE Reranker 精排 -> LLM 生成带引用的回答。

## 功能概览

- 知识库管理：创建、编辑、删除知识库，上传和管理文档。
- 文档入库：支持 PDF、图片、DOC/DOCX、TXT、Markdown、CSV、Excel 等常见资料。
- 异步处理：文档解析、切块、向量化、索引通过后台任务执行，支持失败重试。
- V4+ 检索：Query Rewrite、语义检索、中文/标识符 BM25、加权 RRF、父块重排。
- 问答体验：多轮会话、SSE 流式输出、引用片段、答案反馈。
- 管理能力：用户角色、知识库管理员、后台问题查看、操作审计日志。
- 评估工具：检索阶段评估、完整 RAG 数据集评估、RAGAS 离线评分、向量索引重建。

## 技术栈

| 层级 | 技术 |
| --- | --- |
| 前端 | React、TypeScript、Vite、Vitest |
| 后端 | FastAPI、SQLAlchemy 2.x、Alembic、Pydantic Settings |
| 数据库 | MySQL 8.4，测试环境也支持 SQLite |
| 缓存/任务辅助 | Redis |
| 向量库 | Qdrant，代码中也保留 Memory/Milvus 适配 |
| 文档解析 | MinerU / magic-pdf、PyMuPDF、python-docx、openpyxl |
| 模型服务 | vLLM OpenAI-compatible LLM、BGE-M3 Embedding、BGE Reranker |
| 可选视觉增强 | DashScope Qwen3-VL Flash |

## 目录结构

```text
my-rag/
├── backend/                 # FastAPI 后端
│   ├── app/
│   │   ├── api/v1/          # REST API 路由
│   │   ├── chunking/        # Markdown、父子块、V4+ 切块
│   │   ├── clients/         # LLM、Embedding、Reranker、Qwen-VL 客户端
│   │   ├── models/          # SQLAlchemy 数据模型
│   │   ├── parsers/         # PDF、Office、表格等解析器
│   │   ├── retrievers/      # V4+ 混合检索与重排
│   │   ├── services/        # 业务服务、文档管线、RAG 编排
│   │   └── vector_stores/   # Qdrant、Memory、Milvus 适配
│   ├── alembic/             # 数据库迁移
│   ├── scripts/             # 评估、重建、修复、冒烟脚本
│   └── tests/               # 后端测试
├── frontend/                # React 前端
│   ├── src/api/             # 前端 API 封装
│   ├── src/components/      # 页面组件
│   ├── src/pages/           # 页面入口
│   └── tests/               # 前端测试
├── scripts/                 # 本地模型服务、批量上传、重建索引等脚本
├── docs/                    # 部署、系统流程、评估和专题文档
├── docker-compose.yml       # 本地基础设施：MySQL、Redis、Qdrant
├── docker-compose.autodl.yml # AutoDL 部署：基础设施 + 前后端
├── start-dev.sh             # Linux/macOS 开发启动
├── start-dev.cmd            # Windows cmd 开发启动
└── start-all.sh             # AutoDL/单机全链路启动脚本
```

运行时目录包括 `storage/`、`data/`、`logs/`、`backups/`、`frontend/node_modules/`、模型目录等，这些属于本地数据或缓存，不建议提交到版本库。

## 端口约定

| 服务 | 默认端口 | 说明 |
| --- | ---: | --- |
| 前端 | 5173 | Vite 开发服务或生产静态服务 |
| 后端 | 8010 | FastAPI |
| LLM | 8000 | vLLM OpenAI-compatible chat completions |
| Embedding | 8001 | `/v1/embeddings` |
| Reranker | 8002 | `/v1/rerank` |
| MySQL | 3306 | 业务数据库 |
| Redis | 6379 | 任务/缓存依赖 |
| Qdrant | 6333/6334 | HTTP/gRPC 向量库 |

## 环境准备

### 基础依赖

- Python 3.12
- Node.js 22 或兼容版本
- Docker 与 Docker Compose
- MySQL、Redis、Qdrant 可通过 `docker compose` 启动

首次安装：

```bash
cd /root/autodl-tmp/my-rag

cd backend
python -m pip install -e .

cd ../frontend
npm install
```

### 真实 RAG 模式的模型依赖

`RAG_MODE=real` 时，需要额外准备：

- LLM：默认 `qwen2.5-7B`，通过 vLLM 提供 `/v1/chat/completions`
- Embedding：默认 `bge-m3`，维度 `1024`
- Reranker：默认 `bge-reranker-base`
- 可选：MinerU / magic-pdf，用于复杂 PDF 解析
- 可选：DashScope API Key，用于 Qwen3-VL 视觉增强

项目默认模型路径参考：

```text
/root/autodl-tmp/models/qwen/
/root/autodl-tmp/models/bge-m3/
/root/autodl-tmp/models/bge/
```

## 快速启动

### 方式一：Windows 开发环境

在 Windows `cmd` 中运行：

```bat
cd /d D:\myproject\RAG搭建\my-rag
start-dev.cmd
```

启动后访问：

- 前端：`http://localhost:5173`
- 后端健康检查：`http://localhost:8010/health`
- API 根路径：`http://localhost:8010/api/v1`

检查启动脚本基本文件是否存在：

```bat
start-dev.cmd --check
```

### 方式二：Linux/macOS 开发环境

```bash
cd /root/autodl-tmp/my-rag
cp .env.example .env

# 按需编辑 .env，尤其是 DATABASE_URL、模型服务地址、JWT_SECRET_KEY。
bash start-dev.sh
```

`start-dev.sh` 会启动 MySQL、Redis、Qdrant，执行 Alembic 迁移，然后分别启动后端和前端开发服务。

### 方式三：AutoDL / 单机真实 RAG

如果模型已经放在默认目录，并且 Python 环境变量 `PYTHON_BIN` 指向安装了 vLLM、transformers、sentence-transformers 的环境，可以直接运行：

```bash
cd /root/autodl-tmp/my-rag
cp .env.example .env
bash start-all.sh
```

`start-all.sh` 会依次启动：

1. Qdrant
2. vLLM LLM 服务
3. BGE-M3 Embedding 服务
4. BGE Reranker 服务
5. FastAPI 后端
6. Vite 前端

默认登录账号：

```text
用户名：admin
密码：admin123
```

生产或公网演示前必须修改默认密码策略、`JWT_SECRET_KEY`、数据库密码和 CORS/API 地址。

### 方式四：Docker Compose AutoDL 部署

```bash
cd /root/autodl-tmp/my-rag
cp .env.autodl.example .env.autodl
```

编辑 `.env.autodl`，至少替换：

- `MYSQL_PASSWORD`
- `MYSQL_ROOT_PASSWORD`
- `DATABASE_URL` 中的数据库密码
- `JWT_SECRET_KEY`
- `VITE_API_BASE_URL`
- `CORS_ORIGINS`
- `AUTODL_DATA_DIR`

启动：

```bash
docker compose -f docker-compose.autodl.yml --env-file .env.autodl up -d --build
bash scripts/autodl/check-services.sh
```

更多说明见 [docs/deploy/autodl.md](docs/deploy/autodl.md)。

## 开发模式与真实模式

`.env.example` 默认是较完整的真实 RAG 配置：

```env
RAG_MODE=real
VECTOR_STORE_MODE=qdrant
RERANK_ENABLED=true
QDRANT_COLLECTION=rag_chunks_v4_plus
CHUNK_STRATEGY=v4_plus
```

这种模式适合演示和准生产，但必须保证 LLM、Embedding、Reranker 服务可用。

如果只想开发前端、鉴权、知识库管理等非模型功能，可以改成 mock 模式：

```env
RAG_MODE=mock
VECTOR_STORE_MODE=memory
RERANK_ENABLED=false
```

mock 模式不适合验证真实检索质量，Memory 向量库也不会跨进程持久化。

## 关键配置

项目配置通过项目根目录 `.env` 读取，后端无论从哪里启动都会优先加载根目录 `.env`。

| 变量 | 说明 |
| --- | --- |
| `APP_ENV` | `development` 或 `production` |
| `DATABASE_URL` | SQLAlchemy 数据库连接，开发默认 MySQL |
| `REDIS_URL` | Redis 地址 |
| `RAG_MODE` | `mock` 或 `real` |
| `VECTOR_STORE_MODE` | `qdrant` 或 `memory` |
| `QDRANT_URL` | Qdrant HTTP 地址 |
| `QDRANT_COLLECTION` | 向量集合名，默认 `rag_chunks_v4_plus` |
| `EMBEDDING_DIMENSION` | 向量维度，BGE-M3 默认为 `1024` |
| `VLLM_LLM_BASE_URL` | LLM OpenAI-compatible 服务地址 |
| `VLLM_EMBEDDING_BASE_URL` | Embedding 服务地址 |
| `VLLM_RERANKER_BASE_URL` | Reranker 服务地址 |
| `CHUNK_STRATEGY` | 默认 `v4_plus` |
| `RETRIEVAL_TOP_K` | 召回候选数量 |
| `RERANK_TOP_K` | 送入 LLM 的精排数量 |
| `FILE_STORAGE_DIR` | 原始文件存储目录 |
| `PARSED_STORAGE_DIR` | 解析文本和 MinerU 图片存储目录 |
| `QWEN_VL_ENABLED` | 是否启用 Qwen3-VL 文档视觉增强 |
| `DASHSCOPE_API_KEY` | Qwen3-VL 所需 DashScope Key |

生产环境下，后端会拒绝部分弱配置，例如默认 `JWT_SECRET_KEY`、默认数据库密码、`RAG_MODE=mock` 等。

## 使用流程

1. 打开 `http://localhost:5173`。
2. 使用 `admin / admin123` 登录，或注册普通用户。
3. 进入“知识库管理”，创建知识库。
4. 上传文档，等待状态变为 `READY`。
5. 进入“智能问答”，选择知识库并提问。
6. 查看流式回答、引用片段和来源文档。
7. 管理员可进入“后台管理”和“操作日志”查看问题与审计记录。

常用 API：

```text
POST /api/v1/auth/login
GET  /api/v1/knowledge-bases
POST /api/v1/knowledge-bases
POST /api/v1/knowledge-bases/{kb_id}/documents
GET  /api/v1/documents/{document_id}/preview
GET  /api/v1/documents/{document_id}/chunks
POST /api/v1/chat/sessions
POST /api/v1/chat/sessions/{session_id}/messages/stream
GET  /health
GET  /health/dependencies
```

## 常用脚本

### 启动和检查

```bash
bash start-dev.sh
bash start-all.sh
bash scripts/autodl/check-services.sh
```

### 单独启动模型服务

Embedding：

```bash
CUDA_VISIBLE_DEVICES="" python scripts/model_server.py embedding \
  --model /root/autodl-tmp/models/bge-m3 \
  --port 8001
```

Reranker：

```bash
CUDA_VISIBLE_DEVICES="" python scripts/model_server.py reranker \
  --model /root/autodl-tmp/models/bge \
  --port 8002
```

LLM 通过 vLLM 启动示例：

```bash
python -m vllm.entrypoints.openai.api_server \
  --model /root/autodl-tmp/models/qwen \
  --served-model-name qwen2.5-7B \
  --port 8000 \
  --host 0.0.0.0 \
  --max-model-len 4096 \
  --gpu-memory-utilization 0.88
```

### 批量上传和重建

```bash
python scripts/upload_data.py
python scripts/quick_upload.py
python backend/scripts/rebuild_vector_index.py --dry-run
python backend/scripts/rebuild_vector_index.py --execute
```

### 冒烟测试

```bash
python backend/scripts/smoke_rag_api.py \
  --username admin \
  --password admin123 \
  --kb-name 企业知识库 \
  --expected-source 某个文档名关键字 \
  --question "请根据知识库回答一个问题"
```

## 测试

后端：

```bash
cd backend
pytest
```

前端：

```bash
cd frontend
npm test
npm run build
```

项目中已有大量测试覆盖鉴权、权限、知识库、文档处理、V4+ 切块、混合检索、流式问答、存储修复和前端页面。

## 评估

主要评估脚本位于 `backend/scripts/`：

- `evaluate_rag_dataset.py`：完整问答数据集评估。
- `evaluate_retrieval_stages.py`：检索阶段评估。
- `evaluate_v4_plus_chunks.py`：V4+ 分块质量评估。
- `evaluate_with_ragas.py`：RAGAS 离线评分。
- `compare_rag_answers.py`：答案对比。

RAGAS 依赖与后端环境存在版本冲突，建议使用独立虚拟环境：

```bash
cd /root/autodl-tmp/my-rag
python -m venv .venv-ragas
.venv-ragas/bin/pip install -r backend/requirements-ragas.txt
```

详细说明见 [docs/ragas-evaluation.md](docs/ragas-evaluation.md)。

## 数据和持久化

| 路径 | 内容 |
| --- | --- |
| `storage/files/` | 上传的原始文件 |
| `storage/parsed/` | 解析后的文本、MinerU 图片等 |
| `data/` | 本地测试集和业务数据 |
| `logs/` | 各服务日志和 PID 文件 |
| `backups/` | 修复、恢复、索引重建产生的备份 |
| `redis/` | 本地 Redis AOF 数据 |

恢复和存储修复参考：

- [docs/restore-from-storage.md](docs/restore-from-storage.md)
- `backend/scripts/audit_storage.py`
- `backend/scripts/repair_storage.py`
- `backend/scripts/restore_from_storage.py`

## 常见问题

### 后端启动时报数据库连接失败

先确认 MySQL 已启动：

```bash
docker compose up -d mysql
docker compose ps
```

再检查 `.env` 中 `DATABASE_URL` 的用户名、密码、端口和数据库名是否一致。

### `/health` 正常但问答失败

访问依赖健康检查：

```bash
curl http://localhost:8010/health/dependencies
```

`RAG_MODE=real` 时，LLM、Embedding、Reranker、Qdrant 任一服务不可用都会影响真实问答或文档入库。

### 上传文档后一直无法 READY

检查后端日志和文档任务状态：

```bash
tail -f logs/backend.log
```

常见原因包括：模型服务不可用、Embedding 维度不匹配、MinerU 环境缺失、文件类型不支持、Qdrant 集合维度与 `EMBEDDING_DIMENSION` 不一致。

### 4090 显存不足

当前默认方案是 LLM 使用 GPU，Embedding 和 Reranker 使用 CPU：

```bash
CUDA_VISIBLE_DEVICES="" python scripts/model_server.py embedding ...
CUDA_VISIBLE_DEVICES="" python scripts/model_server.py reranker ...
```

### AutoDL 前端请求后端失败

把公网映射后的后端地址写入：

```env
VITE_API_BASE_URL=http://<autodl-host>:<backend-port>/api/v1
CORS_ORIGINS=http://<autodl-host>:<frontend-port>
```

并重新构建前端容器或重启前端服务。

## 延伸文档

- [系统流程](docs/系统流程.md)
- [系统运行流程](docs/系统运行流程.md)
- [程序完整启动](docs/程序完整启动.md)
- [AutoDL 部署指南](docs/deploy/autodl.md)
- [Qwen-VL 部署说明](docs/deploy/qwen-vl.md)
- [V4+ 检索报告](docs/v4-plus检索报告.md)
- [V4+ 分块评估](docs/v4-plus-chunk-evaluation.md)
- [RAGAS 离线评测](docs/ragas-evaluation.md)
