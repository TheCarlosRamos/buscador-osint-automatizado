"""FastAPI auth endpoints — issue #62.

Mounted by :mod:`src.main`. Swagger documents the request/response shapes
from the Pydantic schemas in :mod:`src.auth.schemas`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from database.models import User
from src.auth import service
from src.auth.dependencies import (
    get_auth_settings,
    get_current_user,
    get_db,
    get_jwt_secret,
    get_request_context,
    get_wazuh_emitter,
    require_role,
)
from src.auth.schemas import (
    AdminResetPasswordRequest,
    AuthenticatedUser,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    TokenPair,
)
from src.auth.service import AuthError, RequestContext
from src.core.config import AuthSettings
from src.observability.wazuh import WazuhEmitter

router = APIRouter(prefix="/api/auth", tags=["auth"])

_require_admin = require_role("ADMINISTRATOR")


def _raise_from_auth_error(exc: AuthError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.code) from exc


@router.post("/login", response_model=TokenPair)
def login_endpoint(
    payload: LoginRequest,
    ctx: RequestContext = Depends(get_request_context),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    secret: str = Depends(get_jwt_secret),
    emitter: WazuhEmitter = Depends(get_wazuh_emitter),
) -> TokenPair:
    try:
        return service.login(db, payload.email, payload.password, settings, secret, ctx, emitter)
    except AuthError as exc:
        _raise_from_auth_error(exc)


@router.post("/refresh", response_model=TokenPair)
def refresh_endpoint(
    payload: RefreshRequest,
    ctx: RequestContext = Depends(get_request_context),
    db: Session = Depends(get_db),
    settings: AuthSettings = Depends(get_auth_settings),
    secret: str = Depends(get_jwt_secret),
) -> TokenPair:
    try:
        return service.refresh(db, payload.refresh_token, settings, secret, ctx)
    except AuthError as exc:
        _raise_from_auth_error(exc)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_endpoint(
    payload: LogoutRequest,
    ctx: RequestContext = Depends(get_request_context),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    service.logout(db, payload.refresh_token, user.id, ctx)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=AuthenticatedUser)
def me_endpoint(user: User = Depends(get_current_user)) -> AuthenticatedUser:
    return AuthenticatedUser(id=user.id, email=user.email, name=user.name, role=user.role)


@router.post("/admin/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def admin_reset_password_endpoint(
    payload: AdminResetPasswordRequest,
    ctx: RequestContext = Depends(get_request_context),
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
) -> Response:
    try:
        service.admin_reset_password(
            db,
            admin=admin,
            target_user_id=payload.target_user_id,
            new_password=payload.new_password,
            admin_password_confirmation=payload.admin_password_confirmation,
            ctx=ctx,
        )
    except AuthError as exc:
        _raise_from_auth_error(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
