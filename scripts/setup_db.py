#!/usr/bin/env python3
"""Ensure the production database is fully initialized before starting backend."""
import sqlite3, sys
from pathlib import Path

DB_PATH = Path("/root/autodl-tmp/my-rag/data/rag.db")
BACKEND_DIR = Path("/root/autodl-tmp/my-rag/backend")

def main():
    need_rebuild = False

    if DB_PATH.exists():
        conn = sqlite3.connect(str(DB_PATH))
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {t[0] for t in cur.fetchall()}
        conn.close()
        if "users" not in tables or "knowledge_bases" not in tables:
            print(f"[setup] DB exists but missing core tables ({tables}), rebuilding...")
            need_rebuild = True
    else:
        print("[setup] DB not found, creating...")
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        need_rebuild = True

    if need_rebuild:
        # Run alembic migrations
        import subprocess, os
        os.chdir(str(BACKEND_DIR))
        subprocess.run(["alembic", "upgrade", "head"], check=True)
        print("[setup] Migrations applied.")

    # Ensure admin user exists
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users WHERE username='admin'")
    if cur.fetchone()[0] == 0:
        import uuid as _uuid
        from passlib.context import CryptContext
        pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
        pw_hash = pwd.hash("admin123")
        uid = str(_uuid.uuid4())
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        cur.execute(
            "INSERT INTO users (id, username, email, password_hash, role, created_at, updated_at) VALUES (?, ?, ?, ?, 'ADMIN', ?, ?)",
            (uid, "admin", "admin@myrag.com", pw_hash, now, now)
        )
        conn.commit()
        print("[setup] Admin user created (admin / admin123).")
    else:
        # Ensure admin role
        cur.execute("UPDATE users SET role='ADMIN' WHERE username='admin'")
        conn.commit()
    conn.close()

    print("[setup] Database ready.")


if __name__ == "__main__":
    main()
