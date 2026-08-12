import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.session import get_async_engine, session_scope
from app.models.document import Document


@pytest.mark.asyncio
async def test_async_sqlite_enables_foreign_keys_and_busy_timeout():
    async with get_async_engine().connect() as connection:
        foreign_keys = (await connection.execute(text("PRAGMA foreign_keys"))).scalar_one()
        busy_timeout = (await connection.execute(text("PRAGMA busy_timeout"))).scalar_one()

    assert foreign_keys == 1
    assert busy_timeout >= 5000


@pytest.mark.asyncio
async def test_async_sqlite_rejects_orphan_documents():
    with pytest.raises(IntegrityError):
        async with session_scope() as db:
            db.add(
                Document(
                    id="orphan-doc",
                    kb_id="missing-kb",
                    owner_id="missing-user",
                    filename="orphan.txt",
                    storage_path="files/orphan.txt",
                )
            )
            await db.flush()
