from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from database.models import Role, Search, User


def role_value(user: User) -> str:
    return user.role.value if isinstance(user.role, Role) else user.role


def ensure_inquiry_access(db: Session, *, inquiry_id: int, user: User) -> None:
    role = role_value(user)
    if role == Role.ADMINISTRATOR.value:
        return

    where_clauses = [Search.inquiry_id == inquiry_id]
    if role == Role.INVESTIGATOR.value:
        where_clauses.append(Search.created_by == user.id)
    elif role == Role.SUPERVISOR.value:
        if user.team_id is None:
            where_clauses.append(Search.created_by == user.id)
        else:
            where_clauses.append(or_(Search.created_by == user.id, User.team_id == user.team_id))
    else:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient_role")

    stmt = select(Search.id).join(User, User.id == Search.created_by, isouter=True).where(*where_clauses).limit(1)
    if db.execute(stmt).first() is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="inquiry_not_in_scope")
