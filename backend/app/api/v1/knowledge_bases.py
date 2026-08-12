from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_current_user
from app.api.v1.serializers import serialize_kb
from app.models.user import User
from app.schemas.knowledge_base import KnowledgeBaseCreate, KnowledgeBaseRead, KnowledgeBaseUpdate
from app.services.knowledge_base_service import (
    create_kb,
    delete_kb,
    get_kb,
    list_kbs,
    update_kb,
)

router = APIRouter(prefix="/knowledge-bases", tags=["knowledge-bases"])


@router.get("", response_model=list[KnowledgeBaseRead])
async def list_items(current_user: User = Depends(get_current_user)):
    return [serialize_kb(item) for item in await list_kbs(current_user)]


@router.post("", response_model=KnowledgeBaseRead, status_code=status.HTTP_201_CREATED)
async def create_item(payload: KnowledgeBaseCreate, current_user: User = Depends(get_current_user)):
    return serialize_kb(await create_kb(payload, current_user))


@router.get("/{kb_id}", response_model=KnowledgeBaseRead)
async def get_item(kb_id: str, current_user: User = Depends(get_current_user)):
    return serialize_kb(await get_kb(kb_id, current_user))


@router.patch("/{kb_id}", response_model=KnowledgeBaseRead)
async def update_item(kb_id: str, payload: KnowledgeBaseUpdate, current_user: User = Depends(get_current_user)):
    return serialize_kb(await update_kb(kb_id, payload, current_user))


@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_item(kb_id: str, current_user: User = Depends(get_current_user)):
    await delete_kb(kb_id, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
