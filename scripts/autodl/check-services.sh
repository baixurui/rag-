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
