from __future__ import annotations

from app.models.user import User
from app.services.admin_question_service import question_records


async def list_question_records(user: User) -> list[dict]:
    return await question_records(user)
