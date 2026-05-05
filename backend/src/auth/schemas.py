"""Pydantic request/response schemas for the auth endpoints.

These also drive the auto-generated OpenAPI / Swagger documentation.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

# Re-exported so the API, the ORM and the service layer share one source of
# truth for these enums (#101 / #125).
from database.models import Role, UserStatus

__all__ = [
    "AdminResetPasswordRequest",
    "AuthenticatedUser",
    "CreateUserRequest",
    "LoginRequest",
    "LogoutRequest",
    "RefreshRequest",
    "Role",
    "TokenPair",
    "UpdateUserStatusRequest",
    "UserListItemResponse",
    "UserListResponse",
    "UserStatus",
]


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


class CreateUserRequest(BaseModel):
    """Body for ``POST /api/auth/admin/users`` — issue #71 (admin user CRUD)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    plain_password: str = Field(..., min_length=8, max_length=256)
    role: Role
    status: UserStatus = UserStatus.ACTIVE


class UpdateUserStatusRequest(BaseModel):
    """Body for ``PATCH /api/auth/admin/users/{user_id}/status`` — issue #71."""

    model_config = ConfigDict(extra="forbid")

    status: UserStatus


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


class UserListItemResponse(BaseModel):
    """One row in the paginated ``GET /api/auth/admin/users`` envelope (#178).

    **Never** carries ``password_hash`` — even though the underlying
    ``User`` model has it, the ADMIN UI lists users without exposing
    credentials. The fields below are the operational ones the admin
    needs to spot lockouts / inactive accounts at a glance.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    name: str
    role: Role
    status: UserStatus
    last_login_at: datetime | None = None
    failed_login_count: int = 0
    locked_until: datetime | None = None
    team_id: int | None = None
    created_at: datetime


class UserListResponse(BaseModel):
    """Paginated envelope for ``GET /api/auth/admin/users`` (#178)."""

    items: list[UserListItemResponse]
    total: int
    page: int
    page_size: int
