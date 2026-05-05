from typing import Annotated, Any

from fastapi import Depends, HTTPException, status


def get_current_user() -> Any:
    """Authentication boundary for deployments that mount the shared auth stack."""
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing_auth_dependency")


def require_role(*allowed_roles: str):
    allowed = frozenset(allowed_roles)

    def _checker(user: Annotated[Any, Depends(get_current_user)]) -> Any:
        role = user.get("role") if isinstance(user, dict) else getattr(user, "role", None)
        if role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")
        return user

    return _checker
