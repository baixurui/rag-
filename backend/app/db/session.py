from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings

_TEST_DATABASE_MARKERS = ("file:testdb", "mode=memory", ":memory:")

_sync_engine: Engine | None = None
_async_engine: AsyncEngine | None = None
_async_factory: async_sessionmaker[AsyncSession] | None = None


def _sync_url(db_url: str) -> str:
    return db_url.replace("+aiosqlite", "").replace("+aiomysql", "")


def _async_url(db_url: str) -> str:
    if "+aiosqlite" in db_url or "+aiomysql" in db_url:
        return db_url
    return db_url.replace("sqlite:///", "sqlite+aiosqlite:///").replace(
        "mysql+pymysql://", "mysql+aiomysql://"
    )


def _sqlite_pragma(engine: Engine) -> None:
    if not engine.url.get_backend_name().startswith("sqlite"):
        return

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


def get_sync_engine() -> Engine:
    global _sync_engine
    if _sync_engine is None:
        url = _sync_url(get_settings().database_url)
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        _sync_engine = create_engine(url, connect_args=connect_args)
        _sqlite_pragma(_sync_engine)
    return _sync_engine


def get_async_engine() -> AsyncEngine:
    global _async_engine
    if _async_engine is None:
        url = _async_url(get_settings().database_url)
        _async_engine = create_async_engine(url, echo=False)
        _sqlite_pragma(_async_engine.sync_engine)
    return _async_engine


def _get_factory() -> async_sessionmaker[AsyncSession]:
    global _async_factory
    if _async_factory is None:
        _async_factory = async_sessionmaker(
            get_async_engine(), class_=AsyncSession, expire_on_commit=False
        )
    return _async_factory


@asynccontextmanager
async def session_scope() -> AsyncGenerator[AsyncSession, None]:
    factory = _get_factory()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    factory = _get_factory()
    async with factory() as session:
        try:
            yield session
        finally:
            await session.close()


def require_test_database_for_reset() -> None:
    database_url = get_settings().database_url
    if not any(marker in database_url for marker in _TEST_DATABASE_MARKERS):
        raise RuntimeError(f"Refusing to reset non-test database: {database_url}")


async def ensure_tables() -> None:
    from app.db.base import Base, import_models
    import_models()
    async with get_async_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def reset_engine_cache() -> None:
    global _sync_engine, _async_engine, _async_factory
    if _sync_engine:
        _sync_engine.dispose()
    if _async_engine:
        import asyncio
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(_async_engine.dispose())
        except RuntimeError:
            pass
    _sync_engine = None
    _async_engine = None
    _async_factory = None
