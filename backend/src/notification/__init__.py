"""Notification service (issue #92).

Public surface re-exported for convenience — call sites should use this module
rather than reaching into :mod:`src.notification.service` directly so the
package can later evolve internal layout without breaking consumers.
"""

from src.notification.service import (
    NotificacaoServiceError,
    NotificationNotFoundError,
    create_notificacao,
    get_notificacoes_pendentes,
    marcar_como_lida,
)

__all__ = [
    "NotificacaoServiceError",
    "NotificationNotFoundError",
    "create_notificacao",
    "get_notificacoes_pendentes",
    "marcar_como_lida",
]
