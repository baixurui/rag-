from fastapi import APIRouter

from app.api.v1.admin_users import router as admin_users_router
from app.api.v1.admin import router as admin_router
from app.api.v1.audit_logs import router as audit_logs_router
from app.api.v1.auth import router as auth_router
from app.api.v1.chat import router as chat_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.documents import router as documents_router
from app.api.v1.downloads import router as downloads_router
from app.api.v1.feedback import router as feedback_router
from app.api.v1.knowledge_bases import router as knowledge_base_router
from app.api.v1.tags import router as tags_router

api_router = APIRouter()
api_router.include_router(auth_router)
api_router.include_router(dashboard_router)
api_router.include_router(knowledge_base_router)
api_router.include_router(documents_router)
api_router.include_router(downloads_router)
api_router.include_router(chat_router)
api_router.include_router(feedback_router)
api_router.include_router(admin_router)
api_router.include_router(admin_users_router)
api_router.include_router(audit_logs_router)
api_router.include_router(tags_router)
