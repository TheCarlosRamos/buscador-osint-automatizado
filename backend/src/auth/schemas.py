"""Pydantic request/response schemas for the auth endpoints.

These also drive the auto-generated OpenAPI / Swagger documentation.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Role = Literal["INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR"]


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=256)


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1)


class LogoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=1)


class AdminResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_user_id: int = Field(..., gt=0)
    new_password: str = Field(..., min_length=8, max_length=256)
    admin_password_confirmation: str = Field(..., min_length=1, max_length=256)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - literal token type, not a credential
    expires_in: int


class AuthenticatedUser(BaseModel):
    id: int
    email: EmailStr
    name: str
    role: Role
