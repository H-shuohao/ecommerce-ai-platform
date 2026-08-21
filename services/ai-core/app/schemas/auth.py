from typing import Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


BusinessRole = Literal[
    "viewer", "service", "admin", "manager", "operator",
    "customer_service", "system_admin",
]


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: int
    refresh_expires_at: int
    role: BusinessRole


class CreateAuthUserRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=8, max_length=200)
    role: BusinessRole


class AuthUserResponse(BaseModel):
    username: str
    role: BusinessRole
    is_active: bool
    created_at: str
    updated_at: str


class LoginAuditResponse(BaseModel):
    id: int
    username: str
    success: bool
    reason: str | None
    client_ip: str | None
    created_at: str


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class SetAuthUserStatusRequest(BaseModel):
    is_active: bool
