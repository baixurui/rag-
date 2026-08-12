from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.user import User


async def write_log(
    db: AsyncSession,
    user: User,
    action: str,
    detail: dict | None = None,
    kb_id: str | None = None,
) -> None:
    log = AuditLog(
        id=uuid4().hex,
        user_id=str(user.id),
        action=action,
        detail=json.dumps(detail or {}, ensure_ascii=False),
        anonymized_user=f"用户***{str(user.id)[-4:]}",
        kb_id=kb_id,
    )
    db.add(log)
    await db.commit()
