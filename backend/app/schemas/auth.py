from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from app.models.user import UserRole


class UserCreate(BaseModel):
    username: str | None = Field(default=None, min_length=2, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=128)

    @model_validator(mode="after")
    def ensure_display_name(self) -> "UserCreate":
        if self.name is None and self.username is not None:
            self.name = self.username
        return self


class LoginRequest(BaseModel):
    username: str | None = None
    email: str | None = None
    password: str

    @model_validator(mode="after")
    def ensure_login_name(self) -> "LoginRequest":
        if self.username is None:
            self.username = self.email
        return self


class UserRead(BaseModel):
    id: str
    username: str | None = None
    name: str
    email: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead
