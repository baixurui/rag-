#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${ROOT}/.env"
PYTHON_BIN="${PYTHON_BIN:-/root/miniconda3/envs/rag/bin/python}"
export PATH="$(dirname "${PYTHON_BIN}"):${PATH}"
QDRANT_BIN="${QDRANT_BIN:-/root/autodl-tmp/qdrant}"
QDRANT_WORKDIR="${QDRANT_WORKDIR:-/root/autodl-tmp}"

cd "${ROOT}"
mkdir -p logs

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

QDRANT_URL="${QDRANT_URL:-http://127.0.0.1:6333}"

healthy() {
  curl -fsS --max-time 3 "$1" >/dev/null 2>&1
}

wait_http() {
  local name="$1"
  local url="$2"
  local attempts="${3:-120}"
  local attempt
  for ((attempt = 1; attempt <= attempts; attempt++)); do
    if healthy "${url}"; then
      echo "OK ${name}: ${url}"
      return 0
    fi
    sleep 1
  done
  echo "FAIL ${name}: ${url}" >&2
  return 1
}

echo "=== 1/6 启动 Qdrant (端口 6333) ==="
if ! healthy "${QDRANT_URL%/}/collections"; then
  if [[ ! -x "${QDRANT_BIN}" ]]; then
    echo "Qdrant binary not executable: ${QDRANT_BIN}" >&2
    exit 1
  fi
  (
    cd "${QDRANT_WORKDIR}"
    nohup "${QDRANT_BIN}" > "${ROOT}/logs/qdrant.log" 2>&1 &
    echo $! > "${ROOT}/logs/qdrant.pid"
  )
fi
wait_http "Qdrant" "${QDRANT_URL%/}/collections" 30

echo "=== 2/6 启动 LLM (Qwen2.5-7B, GPU, 端口 8000) ==="
if ! healthy "http://127.0.0.1:8000/health"; then
  nohup "${PYTHON_BIN}" -m vllm.entrypoints.openai.api_server     --model /root/autodl-tmp/models/qwen     --served-model-name qwen2.5-7B     --port 8000 --host 0.0.0.0     --max-model-len 4096 --gpu-memory-utilization 0.88     > logs/llm.log 2>&1 &
  echo $! > logs/llm.pid
fi
wait_http "LLM" "http://127.0.0.1:8000/health" 300

echo "=== 3/6 启动 Embedding (BGE-M3, CPU, 端口 8001) ==="
if ! healthy "http://127.0.0.1:8001/health"; then
  CUDA_VISIBLE_DEVICES="" nohup "${PYTHON_BIN}" scripts/model_server.py embedding     --model /root/autodl-tmp/models/bge-m3 --port 8001     > logs/embedding.log 2>&1 &
  echo $! > logs/embedding.pid
fi
wait_http "Embedding" "http://127.0.0.1:8001/health" 300

echo "=== 4/6 启动 Reranker (BGE, CPU, 端口 8002) ==="
if ! healthy "http://127.0.0.1:8002/health"; then
  CUDA_VISIBLE_DEVICES="" nohup "${PYTHON_BIN}" scripts/model_server.py reranker     --model /root/autodl-tmp/models/bge --port 8002     > logs/reranker.log 2>&1 &
  echo $! > logs/reranker.pid
fi
wait_http "Reranker" "http://127.0.0.1:8002/health" 300

echo "=== 5/6 迁移数据库并启动后端 (端口 8010) ==="
(
  cd "${ROOT}/backend"
  "${PYTHON_BIN}" -m alembic upgrade head
)
if ! healthy "http://127.0.0.1:8010/health"; then
  (
    cd "${ROOT}/backend"
    nohup "${PYTHON_BIN}" -m uvicorn app.main:app       --host 0.0.0.0 --port 8010       > "${ROOT}/logs/backend.log" 2>&1 &
    echo $! > "${ROOT}/logs/backend.pid"
  )
fi
wait_http "Backend" "http://127.0.0.1:8010/health" 120

echo "=== 6/6 启动前端 (端口 5173) ==="
if ! healthy "http://127.0.0.1:5173"; then
  (
    cd "${ROOT}/frontend"
    nohup npx vite --host 0.0.0.0 --port 5173       > "${ROOT}/logs/frontend.log" 2>&1 &
    echo $! > "${ROOT}/logs/frontend.pid"
  )
fi
wait_http "Frontend" "http://127.0.0.1:5173" 120

echo
echo "所有服务已就绪："
echo "  Qdrant:   ${QDRANT_URL}"
echo "  LLM:      http://localhost:8000"
echo "  Embedding:http://localhost:8001"
echo "  Reranker: http://localhost:8002"
echo "  Backend:  http://localhost:8010"
echo "  Frontend: http://localhost:5173"
echo "默认账号: admin / admin123"
