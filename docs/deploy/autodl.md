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
