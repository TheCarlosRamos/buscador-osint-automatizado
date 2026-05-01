"""Authentication module: login, refresh, logout, admin password reset, user CRUD, RBAC.

Public surface is :data:`router` (FastAPI ``APIRouter``) — mounted by
:mod:`src.main`. The user/session service helpers below are exported for
non-FastAPI callers (CLI tools, Celery tasks, tests).

Issue #62 (auth flow), #71 (user services), #83 (lockout SIEM emit). MFA was
explicitly removed from project scope.
"""

from src.auth.repository import UserAlreadyExistsError
from src.auth.service import (
    AuthError,
    authenticate_user,
    create_user,
    has_role,
    update_user_status,
)

__all__ = [
    "AuthError",
    "UserAlreadyExistsError",
    "authenticate_user",
    "create_user",
    "has_role",
    "update_user_status",
]
