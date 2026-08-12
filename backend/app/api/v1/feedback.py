from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.models.user import User
from app.schemas.chat import FeedbackRequest
from app.services.feedback_service import set_feedback

router = APIRouter(prefix="/messages", tags=["feedback"])


@router.put("/{message_id}/feedback")
async def feedback(message_id: str, payload: FeedbackRequest, current_user: User = Depends(get_current_user)):
    saved = await set_feedback(message_id, payload.value, current_user)
    return {"message_id": str(saved.message_id), "value": str(saved.value)}
