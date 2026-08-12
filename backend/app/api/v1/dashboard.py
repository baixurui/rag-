from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_current_user
from app.db.session import session_scope
from app.models.user import User
from app.services import stats_service
from app.services.dashboard_service import get_summary

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
async def summary(current_user: User = Depends(get_current_user)):
    return await get_summary(current_user)


@router.get("/top-questions")
async def get_top_questions(user: User = Depends(get_current_user)):
    async with session_scope() as db:
        return await stats_service.top_questions(db)


@router.get("/top-documents")
async def get_top_documents(user: User = Depends(get_current_user)):
    async with session_scope() as db:
        return await stats_service.top_documents(db)


@router.get("/feedback-summary")
async def get_feedback_summary(user: User = Depends(get_current_user)):
    async with session_scope() as db:
        return await stats_service.feedback_list(db)
