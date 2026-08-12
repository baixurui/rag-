from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.core.permissions import require_staff
from app.models.user import User
from app.services.rag_service import question_records


def _anonymize(record: dict) -> dict:
    sid = record.pop("session_id", "")
    record["anonymized_user"] = f"用户***{sid[-4:]}" if len(sid) >= 4 else "用户***"
    return record


router = APIRouter(prefix="/admin", tags=["admin-questions"])


@router.get("/questions")
async def list_questions(user: User = Depends(require_staff)):
    records = await question_records(user)
    return [_anonymize(r) for r in records]


@router.get("/questions/{session_id}")
async def get_question(session_id: str, user: User = Depends(require_staff)):
    records = await question_records(user)
    matched = [r for r in records if r.get("session_id") == session_id]
    return [_anonymize(r) for r in matched]
