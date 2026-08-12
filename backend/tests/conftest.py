import os
import sys

import pytest


TEST_DATABASE_URL = "sqlite+aiosqlite:///file:testdb?mode=memory&cache=shared&uri=true"
TEST_SYNC_DATABASE_URL = "sqlite:///file:testdb?mode=memory&cache=shared&uri=true"

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["SYNC_DATABASE_URL"] = TEST_SYNC_DATABASE_URL
os.environ["RAG_MODE"] = "mock"
os.environ["VECTOR_STORE_MODE"] = "memory"
os.environ["CHUNK_STRATEGY"] = "v4_plus"


@pytest.fixture(scope="session", autouse=True)
def _test_db():
    """Use in-memory SQLite — never touch the production DB."""
    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.db.session import reset_engine_cache
    reset_engine_cache()

    from app.registries import discover_all
    discover_all()


@pytest.fixture(autouse=True)
async def _isolate():
    """Fresh tables per test."""
    from app.db.base import Base, import_models
    from app.db.session import get_async_engine

    import_models()
    async with get_async_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with get_async_engine().begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
