# 一键开发启动脚本实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 添加一个根目录 `start-dev.sh`，一键启动 RAG MVP 的开发环境。

**架构：** 脚本在项目根目录运行，先准备 `.env` 与 Docker 基础设施，再并行启动后端和前端。后端使用 `8010` 避免占用 AutoDL/vLLM 的 `8000`。

**技术栈：** Bash、Docker Compose、FastAPI/uvicorn、Vite/npm。

---

## 文件结构

- 创建：`start-dev.sh` — 开发环境启动入口。
- 创建：`docs/superpowers/specs/2026-07-23-start-dev-script-design.md` — 已确认的设计说明。
- 创建：`docs/superpowers/plans/2026-07-23-start-dev-script.md` — 实现计划。

### 任务 1：添加启动脚本

**文件：**
- 创建：`start-dev.sh`

- [x] **步骤 1：编写脚本**

```bash
#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -f .env ]; then
  cp .env.example .env
fi

docker compose up -d mysql redis qdrant

cleanup() {
  jobs -p | xargs -r kill
}
trap cleanup EXIT INT TERM

(cd backend && uvicorn app.main:app --host 0.0.0.0 --port 8010 --reload) &
(cd frontend && VITE_API_BASE_URL=http://localhost:8010/api/v1 npm run dev) &

wait
```

- [ ] **步骤 2：验证语法**

运行：`bash -n start-dev.sh`
预期：无输出且退出码为 `0`。

- [ ] **步骤 3：验证现有项目**

运行：`docker compose config >/dev/null && cd backend && python -m pytest && cd ../frontend && npm test -- --run && npm run build`
预期：Docker Compose 配置有效，后端测试、前端测试和前端构建全部通过。

## 自检

- 覆盖启动基础设施、后端和前端。
- 没有占用 AutoDL/vLLM 的 `8000` 端口。
- 没有引入业务逻辑改动。
