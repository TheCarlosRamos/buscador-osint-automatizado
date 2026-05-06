"""FastAPI auth endpoints — issue #62.

Mounted by :mod:`src.main`. Swagger documents the request/response shapes
from the Pydantic schemas in :mod:`src.auth.schemas`.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from database.models import User
from src.audit import record_audit
from src.auth import repository as repo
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
from src.auth.repository import UserAlreadyExistsError
from src.auth.schemas import (
    AdminResetPasswordRequest,
    AuthenticatedUser,
    CreateUserRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    TokenPair,
    UpdateUserStatusRequest,
    UserListItemResponse,
    UserListResponse,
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


@router.get("/admin/users", response_model=UserListResponse)
def list_admin_users_endpoint(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 20,
    email: str | None = None,
    name: str | None = None,
    role: str | None = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    team_id: int | None = None,
) -> UserListResponse:
    """Paginated users list for the ADMIN viewer (#178).

    Status codes:

    - **403** — caller is not ``ADMINISTRATOR``. Writes
      ``users.access_denied`` with the request context before raising
      so the probe is captured (mirrors the dossier-detail pattern).
      The commit is load-bearing — the HTTPException would otherwise
      roll the audit row back.
    - **200** — paginated envelope with ``UserListItemResponse`` rows.
      Excludes ``password_hash``. Writes ``users.list_viewed`` with
      the filter set in ``details``.
    """
    user_role = user.role.value if hasattr(user.role, "value") else user.role
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    if user_role != "ADMINISTRATOR":
        record_audit(
            db,
            action="users.access_denied",
            target_table="users",
            target_id=None,
            user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            details={
                "requester_role": user_role,
                "endpoint": "GET /api/auth/admin/users",
            },
        )
        # Commit BEFORE raising — see audit/router.py for the full rationale.
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    items, total = repo.list_users(
        db,
        email_substring=email,
        name_substring=name,
        role=role,
        status=status_filter,
        team_id=team_id,
        page=page,
        page_size=page_size,
    )

    record_audit(
        db,
        action="users.list_viewed",
        target_table="users",
        target_id=None,
        user_id=user.id,
        ip=ip,
        user_agent=user_agent,
        details={
            "page": page,
            "page_size": page_size,
            "filters": {
                "email": email,
                "name": name,
                "role": role,
                "status": status_filter,
                "team_id": team_id,
            },
            "total": total,
        },
    )
    db.commit()

    return UserListResponse(
        items=[UserListItemResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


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


@router.post("/admin/users", status_code=status.HTTP_201_CREATED, response_model=AuthenticatedUser)
def admin_create_user_endpoint(
    payload: CreateUserRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
) -> AuthenticatedUser:
    """Create a user. ADMINISTRATOR-only. Maps duplicate emails to HTTP 409."""
    try:
        user = service.create_user(
            db,
            name=payload.name,
            email=payload.email,
            plain_password=payload.plain_password,
            role=payload.role,
            status=payload.status,
            actor=f"user:{admin.id}",
        )
    except UserAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email_already_exists") from exc
    return AuthenticatedUser(id=user.id, email=user.email, name=user.name, role=user.role)


@router.patch("/admin/users/{user_id}/status", response_model=AuthenticatedUser)
def admin_update_user_status_endpoint(
    user_id: int,
    payload: UpdateUserStatusRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
) -> AuthenticatedUser:
    """Soft-delete primitive. ADMINISTRATOR-only.

    Maps ``ValueError("user_not_found")`` → 404. ``invalid_status`` is normally
    caught by the Pydantic ``Literal`` on ``payload.status`` (returns 422); the
    400 path here only fires for callers that bypass the schema (defense in
    depth — should be unreachable in practice).
    """
    try:
        user = service.update_user_status(
            db,
            user_id=user_id,
            new_status=payload.status,
            actor=f"user:{admin.id}",
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "user_not_found":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="user_not_found") from exc
        if msg == "invalid_status":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="invalid_status") from exc
        raise
    return AuthenticatedUser(id=user.id, email=user.email, name=user.name, role=user.role)
