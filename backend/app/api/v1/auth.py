from __future__ import annotations

from fastapi import APIRouter, Depends, status

from app.api.deps import get_current_user
from app.models.user import User
from app.schemas.auth import LoginRequest, TokenResponse, UserCreate, UserRead
from app.services.auth_service import authenticate_user, register_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(payload: UserCreate):
    result = await register_user(payload)
    data = result.model_dump()
    if payload.name and not payload.username:
        data["user"].pop("username", None)
    return data


@router.post("/login")
async def login(payload: LoginRequest):
    result = await authenticate_user(payload)
    data = result.model_dump()
    if payload.email and not payload.username:
        data["user"].pop("username", None)
    return data


@router.get("/me", response_model=UserRead)
async def me(current_user: User = Depends(get_current_user)) -> UserRead:
    return UserRead(
        id=str(current_user.id),
        username=current_user.username,
        name=current_user.username,
        email=current_user.email,
        role=current_user.role.value,
    )
