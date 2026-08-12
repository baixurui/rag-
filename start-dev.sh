#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

BACKEND_PORT="${BACKEND_PORT:-8010}"
FRONTEND_API_BASE_URL="${FRONTEND_API_BASE_URL:-http://localhost:${BACKEND_PORT}/api/v1}"

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example"
fi

echo "Starting infrastructure: mysql redis qdrant"
docker compose up -d mysql redis qdrant

cleanup() {
  echo
  echo "Stopping backend and frontend dev servers..."
  jobs -p | xargs -r kill
}
trap cleanup EXIT INT TERM

echo "Applying backend database migrations"
(
  cd backend
  alembic upgrade head
)

echo "Starting backend: http://localhost:${BACKEND_PORT}"
(
  cd backend
  uvicorn app.main:app --host 0.0.0.0 --port "$BACKEND_PORT" --reload
) &

echo "Starting frontend: http://localhost:5173"
(
  cd frontend
  VITE_API_BASE_URL="$FRONTEND_API_BASE_URL" npm run dev
) &

echo
echo "Development environment is starting:"
echo "- Backend health: http://localhost:${BACKEND_PORT}/health"
echo "- Frontend:       http://localhost:5173"
echo "- API base URL:   ${FRONTEND_API_BASE_URL}"
echo
echo "Press Ctrl+C to stop backend and frontend. Docker services stay running."

wait
