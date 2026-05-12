"""Notification service — issue #92.

Owns the in-app notification inbox: persistence, listing pending alerts for a
given recipient, and marking them as read. Plays the same architectural role
as :mod:`src.audit.service` and :mod:`src.collection.service` — module-level
functions, sync ``Session``, ORM returns (no Pydantic), caller owns
``commit()``. Strictly framework-free: no FastAPI imports, only
SQLAlchemy + ``database.models``.

Portuguese ↔ English mapping (issue #92 names retained on the public surface):

    NOTIFICACAO   -> notifications
      idDestinatario -> recipient_user_id
      tipo           -> notification_type   (renamed to avoid shadowing builtin)
      assunto        -> subject
      corpo          -> body
      status         -> status

The ``status`` column is reused from migration 0013 (``pending`` | ``sent`` |
``failed`` for dispatch logs) with one new value, ``read``, layered on for the
in-app inbox lifecycle. Initial state on creation is ``pending`` (matches
issue #92's "PENDENTE" alias for ``NAO_LIDA``); :func:`marcar_como_lida` flips
it to ``read`` (matches issue #92's "CONCLUIDA" alias for ``LIDA``). Routers
that consume this service should expose the Portuguese surface to callers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog
from sqlalchemy import select

from database.models import Notification

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = structlog.get_logger(__name__)


_STATUS_PENDING = "pending"
_STATUS_READ = "read"

_ALLOWED_NOTIFICATION_TYPES: frozenset[str] = frozenset({"email", "webhook", "in_app"})


class NotificacaoServiceError(ValueError):
    """Base for notification-service domain errors. Inherits ``ValueError`` so
    routers using broad ``except ValueError`` blocks keep mapping to 400."""


class NotificationNotFoundError(NotificacaoServiceError):
    """Raised when ``id_notificacao`` does not match any row."""


def create_notificacao(
    db: Session,
    *,
    id_destinatario: int,
    tipo: str,
    assunto: str,
    corpo: str,
) -> Notification:
    """Persist a new notification destined for ``id_destinatario``.

    The notification is created with ``status='pending'`` (the issue's
    ``NAO_LIDA``/``PENDENTE`` initial state); :func:`marcar_como_lida`
    transitions it to ``read`` once the user opens it.

    Caller owns ``commit()`` — matches the project-wide service contract.
    """
    if tipo not in _ALLOWED_NOTIFICATION_TYPES:
        raise NotificacaoServiceError(f"notification.invalid_type:{tipo}")

    row = Notification(
        recipient_user_id=id_destinatario,
        notification_type=tipo,
        subject=assunto,
        body=corpo,
        status=_STATUS_PENDING,
    )
    db.add(row)
    db.flush()
    logger.info(
        "notification.created",
        notification_id=row.id,
        recipient_user_id=id_destinatario,
        notification_type=tipo,
    )
    return row


def get_notificacoes_pendentes(db: Session, id_destinatario: int) -> list[Notification]:
    """Return the pending notifications for ``id_destinatario``, newest first.

    Pending = ``status='pending'``. The list is ordered by ``created_at``
    descending with ``id`` as a stable tiebreaker so two rows created in the
    same microsecond (SQLite-style timestamp resolution in tests) come back
    deterministically.
    """
    return list(
        db.execute(
            select(Notification)
            .where(
                Notification.recipient_user_id == id_destinatario,
                Notification.status == _STATUS_PENDING,
            )
            .order_by(Notification.created_at.desc(), Notification.id.desc())
        )
        .scalars()
        .all()
    )


def marcar_como_lida(db: Session, id_notificacao: int) -> Notification:
    """Flip a notification's ``status`` to ``read``.

    Idempotent on a row already in ``read``: returns the row unchanged so the
    UI's "mark all as read" button can fire on a partially-read inbox without
    error noise. Other statuses (``sent`` | ``failed`` from email/webhook
    dispatch flows) are left untouched and returned as-is — those rows are
    not inbox items.
    """
    row = db.get(Notification, id_notificacao)
    if row is None:
        raise NotificationNotFoundError(f"notification.not_found:{id_notificacao}")

    if row.status == _STATUS_PENDING:
        row.status = _STATUS_READ
        db.flush()
        logger.info("notification.marked_read", notification_id=row.id)
    return row
