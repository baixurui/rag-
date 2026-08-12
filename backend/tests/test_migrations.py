import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

BACKEND_DIR = Path(__file__).resolve().parent.parent


def test_alembic_upgrade_creates_core_tables(tmp_path, monkeypatch):
    db_path = tmp_path / "persistence.db"
    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", db_url)

    cwd = os.getcwd()
    try:
        os.chdir(BACKEND_DIR)
        cfg = Config("alembic.ini")
        command.upgrade(cfg, "head")
    finally:
        os.chdir(cwd)

    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    engine.dispose()

    expected = {
        "users", "knowledge_bases", "documents", "document_chunks",
        "chat_sessions", "chat_messages", "citations", "feedback",
    }
    missing = expected - tables
    assert not missing, f"Missing tables: {missing}"
