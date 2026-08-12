#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env.autodl"

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "Missing ${ENV_FILE}. Copy .env.autodl.example to .env.autodl first." >&2
  exit 1
fi

cat >&2 <<'MESSAGE'
Model service startup is not configured for this deployment.
Set concrete vLLM startup commands for llm, embedding, and reranker before using this script.
MESSAGE
exit 1
