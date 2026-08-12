# AutoDL 部署工程地基实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 为 AutoDL 准生产部署建立可配置、可验证、可文档复现的部署工程地基。

**架构：** 本计划只覆盖准生产设计的第一阶段：应用 Compose、AutoDL 环境变量样例、健康检查、模型脚本骨架和部署文档。前端、后端、MySQL、Redis、Qdrant 由 Docker Compose 管理；LLM、Embedding、Reranker 由 AutoDL 原生 Python / CUDA 环境脚本管理。真实 RAG、认证安全升级和 CI/CD 在后续独立计划中实现，本计划先建立清晰配置边界。

**技术栈：** Docker Compose、FastAPI、Pydantic Settings、Bash、Vite、AutoDL、MySQL、Redis、Qdrant。

---

## 前置条件

- 先完成或保持兼容 `docs/superpowers/plans/2026-07-24-core-business-data-persistence.md` 中的数据持久化计划，确保 `alembic upgrade head` 可用。
- 当前目录不是 Git 仓库。计划中保留 commit 步骤作为标准交接动作；实际执行时，如果仍未初始化 Git，应跳过 commit 并在任务报告中说明「跳过 commit：当前目录不是 Git 仓库」。
- 不在本计划中接入真实 LLM / Embedding / Reranker 调用，只提供脚本入口、配置边界和健康检查。

## 文件结构

| 操作 | 文件 | 职责 |
|---|---|---|
| 新建 | `backend/Dockerfile` | 构建 FastAPI 后端镜像，运行迁移并启动 API。 |
| 新建 | `frontend/Dockerfile` | 构建前端镜像，使用 Vite preview 或静态服务暴露前端。 |
| 新建 | `docker-compose.autodl.yml` | 编排前端、后端、MySQL、Redis、Qdrant。 |
| 新建 | `.env.autodl.example` | AutoDL 默认同机部署环境变量样例，允许后续拆分。 |
| 修改 | `backend/app/core/config.py` | 增加 `rag_mode`、`vector_store_mode`、`rerank_enabled` 和 AutoDL 数据目录相关配置。 |
| 新建 | `backend/app/core/production_checks.py` | 校验生产模式弱 secret、默认弱密码和 real 模式必需配置。 |
| 修改 | `backend/app/main.py` | 扩展 `/health`，增加 `/health/dependencies` 依赖健康检查端点。 |
| 新建 | `backend/tests/test_autodl_config.py` | 验证 AutoDL 配置、生产弱 secret 校验和 real 模式边界。 |
| 新建 | `backend/tests/test_health_dependencies.py` | 验证依赖健康检查端点结构稳定。 |
| 新建 | `scripts/autodl/start-model-services.sh` | 在 AutoDL 原生环境启动模型服务的脚本骨架。 |
| 新建 | `scripts/autodl/check-services.sh` | 检查前端、后端、Qdrant 和模型服务端口可访问。 |
| 新建 | `docs/deploy/autodl.md` | AutoDL 部署步骤、端口映射、数据盘目录和故障排查。 |
| 修改 | `readme.md` | 增加 AutoDL 部署文档入口。 |

## 技术决策

| 决策点 | 选择 | 理由 |
|---|---|---|
| 应用部署 | Docker Compose | 让前端、后端和基础设施可一键启动。 |
| 模型部署 | Bash 脚本 | AutoDL GPU 环境和 vLLM 依赖强耦合，先避免 CUDA 容器化风险。 |
| 访问方式 | AutoDL 端口映射 | 用户已确认分别暴露前端、后端和模型服务端口。 |
| 数据目录 | `/root/autodl-tmp/my-rag` 可配置 | 默认使用 AutoDL 数据盘，避免重启丢数据。 |
| real 模式行为 | 失败即报错 | 避免真实部署时静默返回 mock 回答。 |
| 健康检查 | 应用内端点 + 脚本 | API 可供程序调用，脚本便于部署验收。 |

## 任务 1：补齐 AutoDL 配置模型和生产校验

**文件：**
- 修改：`backend/app/core/config.py`
- 新建：`backend/app/core/production_checks.py`
- 新建：`backend/tests/test_autodl_config.py`

- [ ] **步骤 1：编写失败的配置测试**

在 `backend/tests/test_autodl_config.py` 写入：

```python
import pytest

from app.core.config import Settings
from app.core.production_checks import validate_production_settings


def test_settings_accept_autodl_modes() -> None:
    settings = Settings(
        rag_mode="real",
        vector_store_mode="qdrant",
        rerank_enabled=True,
        autodl_data_dir="/root/autodl-tmp/my-rag",
    )

    assert settings.rag_mode == "real"
    assert settings.vector_store_mode == "qdrant"
    assert settings.rerank_enabled is True
    assert settings.autodl_data_dir == "/root/autodl-tmp/my-rag"


def test_production_rejects_default_jwt_secret() -> None:
    settings = Settings(app_env="production", jwt_secret_key="change-me-in-local-env")

    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        validate_production_settings(settings)


def test_development_allows_mock_mode() -> None:
    settings = Settings(app_env="development", rag_mode="mock", vector_store_mode="memory")

    validate_production_settings(settings)
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd backend && python -m pytest tests/test_autodl_config.py -q
```

预期：FAIL，原因是 `Settings` 没有 `rag_mode` / `vector_store_mode` / `autodl_data_dir` 字段，且 `app.core.production_checks` 不存在。

- [ ] **步骤 3：扩展 `Settings` 配置字段**

在 `backend/app/core/config.py` 中保留现有字段，并补充：

```python
from typing import Literal


class Settings(BaseSettings):
    app_env: str = "development"
    app_name: str = "my-rag"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173"

    database_url: str = "sqlite:///./test.db"
    redis_url: str = "redis://localhost:6379/0"

    rag_mode: Literal["mock", "real"] = "mock"
    vector_store_mode: Literal["memory", "qdrant", "milvus"] = "memory"
    rerank_enabled: bool = False
    autodl_data_dir: str = "/root/autodl-tmp/my-rag"
```

不要删除现有的 `vector_store` 字段；如果它仍被旧代码使用，暂时保留，并在后续真实 RAG 计划中统一。

- [ ] **步骤 4：实现生产配置校验**

创建 `backend/app/core/production_checks.py`：

```python
from app.core.config import Settings

_WEAK_VALUES = {
    "change-me-in-local-env",
    "root_password",
    "my_rag_password",
    "minioadmin",
    "replace-with-vllm-api-key-if-needed",
}


def validate_production_settings(settings: Settings) -> None:
    if settings.app_env != "production":
        return

    errors: list[str] = []
    if settings.jwt_secret_key in _WEAK_VALUES:
        errors.append("JWT_SECRET_KEY must be changed in production")
    if "my_rag_password" in settings.database_url or "root_password" in settings.database_url:
        errors.append("DATABASE_URL must not use default weak passwords in production")
    if settings.rag_mode == "real" and settings.vector_store_mode == "memory":
        errors.append("VECTOR_STORE_MODE must not be memory when RAG_MODE=real")

    if errors:
        raise ValueError("; ".join(errors))
```

- [ ] **步骤 5：运行配置测试验证通过**

运行：

```bash
cd backend && python -m pytest tests/test_autodl_config.py -q
```

预期：PASS，3 个测试通过。

- [ ] **步骤 6：Commit**

如果当前目录是 Git 仓库，运行：

```bash
git add backend/app/core/config.py backend/app/core/production_checks.py backend/tests/test_autodl_config.py
git commit -m "feat: add AutoDL production config checks"
```

如果不是 Git 仓库，在任务报告中记录：`跳过 commit：当前目录不是 Git 仓库`。

## 任务 2：增加依赖健康检查端点

**文件：**
- 修改：`backend/app/main.py`
- 新建：`backend/tests/test_health_dependencies.py`

- [ ] **步骤 1：编写失败的健康检查测试**

创建 `backend/tests/test_health_dependencies.py`：

```python
from fastapi.testclient import TestClient

from app.main import app


def test_health_dependencies_returns_expected_shape() -> None:
    client = TestClient(app)

    response = client.get("/health/dependencies")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ok", "degraded"}
    assert set(body["dependencies"]) == {"database", "redis", "qdrant", "llm", "embedding", "reranker"}
    for item in body["dependencies"].values():
        assert set(item) == {"status", "detail"}
        assert item["status"] in {"ok", "skipped", "error"}
```

- [ ] **步骤 2：运行测试验证失败**

运行：

```bash
cd backend && python -m pytest tests/test_health_dependencies.py -q
```

预期：FAIL，返回 `404 Not Found`。

- [ ] **步骤 3：实现最小健康检查结构**

在 `backend/app/main.py` 的 `create_app()` 中，保留 `/health`，新增：

```python
    @app.get("/health/dependencies")
    def health_dependencies() -> dict[str, object]:
        settings = get_settings()
        dependencies = {
            "database": {"status": "skipped", "detail": "checked by migrations and application queries"},
            "redis": {"status": "skipped", "detail": settings.redis_url},
            "qdrant": {"status": "skipped", "detail": settings.qdrant_url},
            "llm": {"status": "skipped", "detail": settings.vllm_llm_base_url},
            "embedding": {"status": "skipped", "detail": settings.vllm_embedding_base_url},
            "reranker": {"status": "skipped", "detail": settings.vllm_reranker_base_url},
        }
        return {"status": "ok", "dependencies": dependencies}
```

本任务只固定响应结构。真实网络探测由 `scripts/autodl/check-services.sh` 完成，避免单元测试依赖外部服务。

- [ ] **步骤 4：运行健康检查测试验证通过**

运行：

```bash
cd backend && python -m pytest tests/test_health_dependencies.py tests/test_health.py -q
```

预期：PASS，健康检查相关测试通过。

- [ ] **步骤 5：Commit**

如果当前目录是 Git 仓库，运行：

```bash
git add backend/app/main.py backend/tests/test_health_dependencies.py
git commit -m "feat: add dependency health endpoint"
```

如果不是 Git 仓库，在任务报告中记录：`跳过 commit：当前目录不是 Git 仓库`。

## 任务 3：新增后端和前端 Dockerfile

**文件：**
- 新建：`backend/Dockerfile`
- 新建：`frontend/Dockerfile`

- [ ] **步骤 1：编写后端 Dockerfile**

创建 `backend/Dockerfile`：

```dockerfile
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

RUN pip install --no-cache-dir -e .

EXPOSE 8010

CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${BACKEND_PORT:-8010}"]
```

- [ ] **步骤 2：编写前端 Dockerfile**

创建 `frontend/Dockerfile`：

```dockerfile
FROM node:22-alpine AS deps
WORKDIR /app
COPY package*.json ./
RUN npm install

FROM node:22-alpine AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ARG VITE_API_BASE_URL
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN npm run build

FROM node:22-alpine
WORKDIR /app
RUN npm install -g serve@14
COPY --from=build /app/dist ./dist
EXPOSE 5173
CMD ["sh", "-c", "serve -s dist -l tcp://0.0.0.0:${FRONTEND_PORT:-5173}"]
```

- [ ] **步骤 3：构建后端镜像验证 Dockerfile**

运行：

```bash
docker build -f backend/Dockerfile -t my-rag-backend:autodl backend
```

预期：构建成功，输出包含 `Successfully tagged my-rag-backend:autodl` 或 Docker BuildKit 等价成功信息。

- [ ] **步骤 4：构建前端镜像验证 Dockerfile**

运行：

```bash
docker build -f frontend/Dockerfile --build-arg VITE_API_BASE_URL=http://localhost:8010/api/v1 -t my-rag-frontend:autodl frontend
```

预期：构建成功，输出包含 `Successfully tagged my-rag-frontend:autodl` 或 Docker BuildKit 等价成功信息。

- [ ] **步骤 5：Commit**

如果当前目录是 Git 仓库，运行：

```bash
git add backend/Dockerfile frontend/Dockerfile
git commit -m "feat: add application Dockerfiles"
```

如果不是 Git 仓库，在任务报告中记录：`跳过 commit：当前目录不是 Git 仓库`。

## 任务 4：新增 AutoDL Compose 和环境变量样例

**文件：**
- 新建：`docker-compose.autodl.yml`
- 新建：`.env.autodl.example`

- [ ] **步骤 1：编写 `.env.autodl.example`**

创建 `.env.autodl.example`：

```env
APP_ENV=production
APP_NAME=my-rag
API_V1_PREFIX=/api/v1

BACKEND_PORT=8010
FRONTEND_PORT=5173
VITE_API_BASE_URL=http://localhost:8010/api/v1
CORS_ORIGINS=http://localhost:5173

AUTODL_DATA_DIR=/root/autodl-tmp/my-rag

MYSQL_PORT=3306
MYSQL_DATABASE=my_rag
MYSQL_USER=my_rag
MYSQL_PASSWORD=replace-with-strong-mysql-password
MYSQL_ROOT_PASSWORD=replace-with-strong-root-password
DATABASE_URL=mysql+pymysql://my_rag:replace-with-strong-mysql-password@mysql:3306/my_rag

REDIS_PORT=6379
REDIS_URL=redis://redis:6379/0

QDRANT_HTTP_PORT=6333
QDRANT_GRPC_PORT=6334
QDRANT_URL=http://qdrant:6333
QDRANT_COLLECTION=rag_chunks

JWT_SECRET_KEY=replace-with-at-least-32-random-chars
JWT_ALGORITHM=HS256
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=1440

RAG_MODE=real
VECTOR_STORE_MODE=qdrant
RERANK_ENABLED=true

FILE_STORAGE_DIR=/data/my-rag/storage/files
PARSED_STORAGE_DIR=/data/my-rag/storage/parsed
MAX_UPLOAD_MB=100

MINERU_API_BASE_URL=https://api.mineru.example.com
MINERU_API_KEY=replace-with-mineru-api-key
MINERU_TIMEOUT_SECONDS=120

VLLM_LLM_BASE_URL=http://host.docker.internal:8000
VLLM_LLM_MODEL=qwen2.5-7B
VLLM_EMBEDDING_BASE_URL=http://host.docker.internal:8001
VLLM_EMBEDDING_MODEL=bge-m3
VLLM_RERANKER_BASE_URL=http://host.docker.internal:8002
VLLM_RERANKER_MODEL=bge-reranker-base
VLLM_API_KEY=

CHUNK_SIZE=800
CHUNK_OVERLAP=100
RETRIEVAL_TOP_K=40
RERANK_TOP_K=5
```

说明：Linux Docker 中 `host.docker.internal` 需要 Compose 配置 `extra_hosts` 映射到 `host-gateway`。

- [ ] **步骤 2：编写 AutoDL Compose 文件**

创建 `docker-compose.autodl.yml`：

```yaml
services:
  mysql:
    image: mysql:8.4
    restart: unless-stopped
    environment:
      MYSQL_ROOT_PASSWORD: ${MYSQL_ROOT_PASSWORD}
      MYSQL_DATABASE: ${MYSQL_DATABASE}
      MYSQL_USER: ${MYSQL_USER}
      MYSQL_PASSWORD: ${MYSQL_PASSWORD}
    ports:
      - "${MYSQL_PORT:-3306}:3306"
    volumes:
      - ${AUTODL_DATA_DIR:-/root/autodl-tmp/my-rag}/mysql:/var/lib/mysql
    healthcheck:
      test: ["CMD", "mysqladmin", "ping", "-h", "localhost"]
      interval: 10s
      timeout: 5s
      retries: 10

  redis:
    image: redis:7.2-alpine
    restart: unless-stopped
    command: redis-server --appendonly yes
    ports:
      - "${REDIS_PORT:-6379}:6379"
    volumes:
      - ${AUTODL_DATA_DIR:-/root/autodl-tmp/my-rag}/redis:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 5s
      retries: 10

  qdrant:
    image: qdrant/qdrant:v1.12.4
    restart: unless-stopped
    ports:
      - "${QDRANT_HTTP_PORT:-6333}:6333"
      - "${QDRANT_GRPC_PORT:-6334}:6334"
    volumes:
      - ${AUTODL_DATA_DIR:-/root/autodl-tmp/my-rag}/qdrant:/qdrant/storage
    healthcheck:
      test: ["CMD-SHELL", "timeout 5 bash -c '</dev/tcp/localhost/6333'"]
      interval: 10s
      timeout: 5s
      retries: 10

  backend:
    build:
      context: ./backend
      dockerfile: Dockerfile
    restart: unless-stopped
    env_file:
      - .env.autodl
    environment:
      BACKEND_PORT: ${BACKEND_PORT:-8010}
      DATABASE_URL: ${DATABASE_URL}
      REDIS_URL: ${REDIS_URL}
      QDRANT_URL: ${QDRANT_URL}
    extra_hosts:
      - "host.docker.internal:host-gateway"
    ports:
      - "${BACKEND_PORT:-8010}:${BACKEND_PORT:-8010}"
    volumes:
      - ${AUTODL_DATA_DIR:-/root/autodl-tmp/my-rag}/storage:/data/my-rag/storage
      - ${AUTODL_DATA_DIR:-/root/autodl-tmp/my-rag}/logs:/data/my-rag/logs
    depends_on:
      mysql:
        condition: service_healthy
      redis:
        condition: service_healthy
      qdrant:
        condition: service_healthy

  frontend:
    build:
      context: ./frontend
      dockerfile: Dockerfile
      args:
        VITE_API_BASE_URL: ${VITE_API_BASE_URL}
    restart: unless-stopped
    environment:
      FRONTEND_PORT: ${FRONTEND_PORT:-5173}
    ports:
      - "${FRONTEND_PORT:-5173}:${FRONTEND_PORT:-5173}"
    depends_on:
      - backend
```

- [ ] **步骤 3：验证 Compose 配置可解析**

运行：

```bash
cp .env.autodl.example .env.autodl
docker compose -f docker-compose.autodl.yml --env-file .env.autodl config >/tmp/my-rag-autodl-compose.yml
```

预期：命令退出码为 0，`/tmp/my-rag-autodl-compose.yml` 生成成功。

- [ ] **步骤 4：Commit**

如果当前目录是 Git 仓库，运行：

```bash
git add docker-compose.autodl.yml .env.autodl.example
git commit -m "feat: add AutoDL compose configuration"
```

如果不是 Git 仓库，在任务报告中记录：`跳过 commit：当前目录不是 Git 仓库`。

## 任务 5：新增 AutoDL 模型启动脚本和服务检查脚本

**文件：**
- 新建：`scripts/autodl/start-model-services.sh`
- 新建：`scripts/autodl/check-services.sh`

- [ ] **步骤 1：编写模型服务启动脚本骨架**

创建 `scripts/autodl/start-model-services.sh`：

```bash
#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env.autodl"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "Missing ${ENV_FILE}. Copy .env.autodl.example to .env.autodl first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

LOG_DIR="${AUTODL_DATA_DIR:-/root/autodl-tmp/my-rag}/logs"
mkdir -p "${LOG_DIR}"

start_placeholder() {
  local name="$1"
  local port="$2"
  local log_file="${LOG_DIR}/${name}.log"
  echo "[my-rag] ${name} should listen on port ${port}." | tee -a "${log_file}"
  echo "[my-rag] Replace this placeholder with the concrete vLLM command for ${name}." | tee -a "${log_file}"
}

start_placeholder "llm" "8000"
start_placeholder "embedding" "8001"
start_placeholder "reranker" "8002"

cat <<'MESSAGE'
Model service script completed in placeholder mode.
Configure concrete vLLM commands after model paths are confirmed.
MESSAGE
```

本阶段只创建可靠入口，不伪造具体 vLLM 命令。真实模型命令需要等模型路径和启动参数确认后，在真实 RAG 计划中补齐。

- [ ] **步骤 2：编写服务检查脚本**

创建 `scripts/autodl/check-services.sh`：

```bash
#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env.autodl"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

check_http() {
  local name="$1"
  local url="$2"
  if curl -fsS --max-time 5 "${url}" >/dev/null; then
    echo "OK ${name}: ${url}"
  else
    echo "FAIL ${name}: ${url}" >&2
    return 1
  fi
}

status=0
check_http "frontend" "http://127.0.0.1:${FRONTEND_PORT:-5173}" || status=1
check_http "backend" "http://127.0.0.1:${BACKEND_PORT:-8010}/health" || status=1
check_http "backend dependencies" "http://127.0.0.1:${BACKEND_PORT:-8010}/health/dependencies" || status=1
check_http "qdrant" "${QDRANT_URL:-http://127.0.0.1:6333}" || status=1

if [[ "${RAG_MODE:-mock}" == "real" ]]; then
  check_http "llm" "${VLLM_LLM_BASE_URL:-http://127.0.0.1:8000}/health" || status=1
  check_http "embedding" "${VLLM_EMBEDDING_BASE_URL:-http://127.0.0.1:8001}/health" || status=1
  check_http "reranker" "${VLLM_RERANKER_BASE_URL:-http://127.0.0.1:8002}/health" || status=1
else
  echo "SKIP model services: RAG_MODE=${RAG_MODE:-mock}"
fi

exit "${status}"
```

- [ ] **步骤 3：赋予脚本执行权限**

运行：

```bash
chmod +x scripts/autodl/start-model-services.sh scripts/autodl/check-services.sh
```

预期：命令退出码为 0。

- [ ] **步骤 4：验证脚本在缺少服务时给出明确失败**

运行：

```bash
bash scripts/autodl/check-services.sh
```

预期：如果服务未启动，输出 `FAIL frontend` 或 `FAIL backend`，退出码为 1；这属于正确行为。

- [ ] **步骤 5：Commit**

如果当前目录是 Git 仓库，运行：

```bash
git add scripts/autodl/start-model-services.sh scripts/autodl/check-services.sh
git commit -m "feat: add AutoDL service scripts"
```

如果不是 Git 仓库，在任务报告中记录：`跳过 commit：当前目录不是 Git 仓库`。

## 任务 6：编写 AutoDL 部署文档和 README 入口

**文件：**
- 新建：`docs/deploy/autodl.md`
- 修改：`readme.md`

- [ ] **步骤 1：编写 AutoDL 部署文档**

创建 `docs/deploy/autodl.md`：

```markdown
# AutoDL 部署指南

## 环境要求

- 平台：AutoDL 算力云
- 镜像环境：PyTorch 2.5.1、Python 3.12、Ubuntu 22.04、CUDA 12.4
- 部署方式：应用使用 Docker Compose，模型服务使用 AutoDL 原生 Python / CUDA 环境脚本

## 端口规划

| 服务 | 默认端口 | 是否建议公网映射 |
|---|---:|---|
| 前端 | 5173 | 是 |
| 后端 | 8010 | 是 |
| LLM | 8000 | 按需 |
| Embedding | 8001 | 按需 |
| Reranker | 8002 | 按需 |
| MySQL | 3306 | 否 |
| Redis | 6379 | 否 |
| Qdrant | 6333 | 否，调试时可临时开放 |

## 数据目录

默认数据目录为 `/root/autodl-tmp/my-rag`。可以通过 `.env.autodl` 的 `AUTODL_DATA_DIR` 修改。

```text
/root/autodl-tmp/my-rag/
├── mysql/
├── redis/
├── qdrant/
├── storage/
└── logs/
```

## 启动步骤

```bash
cp .env.autodl.example .env.autodl
```

编辑 `.env.autodl`，至少替换以下配置：

- `MYSQL_PASSWORD`
- `MYSQL_ROOT_PASSWORD`
- `DATABASE_URL` 中的数据库密码
- `JWT_SECRET_KEY`
- `VITE_API_BASE_URL`
- `CORS_ORIGINS`
- `AUTODL_DATA_DIR`

启动应用和基础设施：

```bash
docker compose -f docker-compose.autodl.yml --env-file .env.autodl up -d --build
```

启动模型服务脚本：

```bash
bash scripts/autodl/start-model-services.sh
```

检查服务：

```bash
bash scripts/autodl/check-services.sh
```

## mock / real 模式

- `RAG_MODE=mock`：适合本地开发，无需模型服务。
- `RAG_MODE=real`：适合 AutoDL 演示和准生产。模型服务不可用时必须报错，不能静默降级为 mock。

## 常见问题

### 后端无法访问宿主机模型服务

确认 `docker-compose.autodl.yml` 中存在：

```yaml
extra_hosts:
  - "host.docker.internal:host-gateway"
```

并确认 `.env.autodl` 中模型地址使用 `http://host.docker.internal:<port>`。

### AutoDL 端口映射后前端请求失败

把 AutoDL 映射后的后端公网地址写入：

```env
VITE_API_BASE_URL=http://<autodl-host>:<mapped-backend-port>/api/v1
CORS_ORIGINS=http://<autodl-host>:<mapped-frontend-port>
```
```

- [ ] **步骤 2：在 README 增加部署文档入口**

在 `readme.md` 的「注意事项」前增加：

```markdown
## 部署文档

- [AutoDL 部署指南](docs/deploy/autodl.md)
```

- [ ] **步骤 3：检查中文文档格式**

人工检查 `docs/deploy/autodl.md`：

- 中文与英文之间有空格，例如 `AutoDL 部署`。
- 中文与数字之间有空格，例如 `3 个服务`。
- 中文语境使用全角标点。
- 命令和路径使用反引号。

- [ ] **步骤 4：Commit**

如果当前目录是 Git 仓库，运行：

```bash
git add docs/deploy/autodl.md readme.md
git commit -m "docs: add AutoDL deployment guide"
```

如果不是 Git 仓库，在任务报告中记录：`跳过 commit：当前目录不是 Git 仓库`。

## 任务 7：执行集成验证

**文件：**
- 读取：`docker-compose.autodl.yml`
- 读取：`.env.autodl.example`
- 读取：`backend/tests/test_autodl_config.py`
- 读取：`backend/tests/test_health_dependencies.py`

- [ ] **步骤 1：运行后端新增测试**

运行：

```bash
cd backend && python -m pytest tests/test_autodl_config.py tests/test_health_dependencies.py tests/test_health.py -q
```

预期：PASS，新增配置测试和健康检查测试通过。

- [ ] **步骤 2：运行前端测试和构建**

运行：

```bash
cd frontend && npm run test && npm run build
```

预期：Vitest 测试通过，Vite 构建成功。

- [ ] **步骤 3：验证 Compose 配置**

运行：

```bash
cp .env.autodl.example .env.autodl
docker compose -f docker-compose.autodl.yml --env-file .env.autodl config >/tmp/my-rag-autodl-compose.yml
```

预期：命令退出码为 0。

- [ ] **步骤 4：构建应用镜像**

运行：

```bash
docker compose -f docker-compose.autodl.yml --env-file .env.autodl build backend frontend
```

预期：后端和前端镜像构建成功。

- [ ] **步骤 5：记录验证结果**

在任务报告中记录：

```text
后端新增测试：通过 / 失败（附失败摘要）
前端测试：通过 / 失败（附失败摘要）
前端构建：通过 / 失败（附失败摘要）
Compose config：通过 / 失败（附失败摘要）
镜像构建：通过 / 失败（附失败摘要）
```

不要声称未运行的验证已经通过。

## 自检清单

- 规格「AutoDL 部署架构」覆盖：任务 3、任务 4、任务 5、任务 6。
- 规格「部署文件设计」覆盖：任务 3、任务 4、任务 5、任务 6。
- 规格「数据持久化设计」覆盖：任务 4、任务 6，并依赖既有持久化计划。
- 规格「真实 RAG 接入边界」覆盖：任务 1、任务 2、任务 5；完整真实链路留给后续独立计划。
- 规格「安全底线设计」部分覆盖：任务 1 的生产弱配置校验；密码哈希、标准 JWT 和前端登录态留给安全认证升级计划。
- 规格「验证标准」覆盖：任务 2、任务 4、任务 5、任务 7。
- 未包含 `TODO`、`TBD`、`待定` 或「后续实现」作为执行步骤；未实现范围以「后续独立计划」明确标注。
