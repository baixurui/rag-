from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.core.permissions import require_staff
from app.db.session import session_scope
from app.models.audit_log import AuditLog
from app.models.user import User

router = APIRouter(prefix="/admin", tags=["audit-logs"])


@router.get("/audit-logs")
async def list_logs(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    action: str | None = None,
    kb_id: str | None = None,
    user: User = Depends(require_staff),
):
    async with session_scope() as db:
        stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).offset((page - 1) * size).limit(size)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if kb_id:
            stmt = stmt.where(AuditLog.kb_id == kb_id)
        result = await db.execute(stmt)
        rows = list(result.scalars().all())
        db.expunge_all()
        return [
            {
                "id": r.id,
                "anonymized_user": r.anonymized_user,
                "action": r.action,
                "detail": r.detail,
                "kb_id": r.kb_id,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]


@router.get("/audit-logs/{log_id}")
async def get_log(log_id: str, user: User = Depends(require_staff)):
    async with session_scope() as db:
        log = await db.get(AuditLog, log_id)
        if not log:
            from fastapi import HTTPException, status
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="日志不存在")
        db.expunge(log)
        return {
            "id": log.id,
            "anonymized_user": log.anonymized_user,
            "action": log.action,
            "detail": log.detail,
            "kb_id": log.kb_id,
            "created_at": log.created_at.isoformat() if log.created_at else None,
        }
