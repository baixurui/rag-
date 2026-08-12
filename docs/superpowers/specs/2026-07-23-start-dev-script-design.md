# 一键开发启动脚本设计

## 目标

为当前 RAG MVP 提供一个根目录启动脚本，减少每次手动启动基础设施、后端和前端的步骤。

## 方案

采用根目录 `start-dev.sh`。脚本负责在 `.env` 不存在时从 `.env.example` 生成本地配置，启动 `mysql`、`redis` 和 `qdrant`，再并行启动 FastAPI 后端与 Vite 前端。

后端固定使用 `8010` 端口，避免与 AutoDL/vLLM 的 `8000` LLM 服务冲突。前端通过 `VITE_API_BASE_URL=http://localhost:8010/api/v1` 指向后端。

## 边界

- 不启动 Milvus profile。
- 不自动安装 Python 或 npm 依赖。
- 不接管 AutoDL/vLLM 服务启动。
- 不修改现有后端或前端业务逻辑。

## 验收

- 运行 `bash start-dev.sh` 可以启动基础设施、后端和前端。
- 脚本输出后端与前端访问地址。
- 停止脚本时会结束本地后端和前端子进程。
