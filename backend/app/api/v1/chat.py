from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_user
from app.api.v1.serializers import serialize_message, serialize_session
from app.models.user import User
from app.schemas.chat import (
    ChatMessageCreate,
    ChatMessageRead,
    ChatMessageResponse,
    ChatSessionCreate,
    ChatSessionRead,
    ChatSessionUpdate,
)
from app.services.rag_service import (
    create_session,
    delete_session,
    list_messages,
    list_sessions,
    send_message,
    stream_chat,
    update_session,
)

router = APIRouter(prefix="/chat", tags=["chat"])


@router.get("/sessions", response_model=list[ChatSessionRead])
async def sessions(current_user: User = Depends(get_current_user)):
    return [serialize_session(s) for s in await list_sessions(current_user)]


@router.post("/sessions", response_model=ChatSessionRead, status_code=201)
async def create(payload: ChatSessionCreate, current_user: User = Depends(get_current_user)):
    return serialize_session(await create_session(payload, current_user))


@router.patch("/sessions/{session_id}", response_model=ChatSessionRead)
async def rename(session_id: str, payload: ChatSessionUpdate, current_user: User = Depends(get_current_user)):
    return serialize_session(await update_session(session_id, payload, current_user))


@router.delete("/sessions/{session_id}", status_code=204)
async def remove(session_id: str, current_user: User = Depends(get_current_user)):
    await delete_session(session_id, current_user)


@router.get("/sessions/{session_id}/messages", response_model=list[ChatMessageRead])
async def messages(session_id: str, current_user: User = Depends(get_current_user)):
    return [serialize_message(m, lowercase_role=True) for m in await list_messages(session_id, current_user)]


@router.post("/sessions/{session_id}/messages", response_model=ChatMessageResponse)
async def send(session_id: str, payload: ChatMessageCreate, current_user: User = Depends(get_current_user)):
    return await send_message(session_id, payload, current_user)


@router.get("/sessions/{session_id}/stream")
async def stream_get(
    session_id: str,
    content: str = Query(...),
    current_user: User = Depends(get_current_user),
):
    return StreamingResponse(
        stream_chat(session_id, content, current_user),
        media_type="text/event-stream",
    )


@router.post("/sessions/{session_id}/messages/stream")
async def stream(session_id: str, payload: ChatMessageCreate, current_user: User = Depends(get_current_user)):
    return StreamingResponse(
        stream_chat(session_id, payload.content, current_user),
        media_type="text/event-stream",
    )
