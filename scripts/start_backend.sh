#!/bin/bash
# Always start from backend directory
set -e
cd /root/autodl-tmp/my-rag/backend
python3 /root/autodl-tmp/my-rag/scripts/setup_db.py
exec uvicorn app.main:app --host 0.0.0.0 --port 8010
