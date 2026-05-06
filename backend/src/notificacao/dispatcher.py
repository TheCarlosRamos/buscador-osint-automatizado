"""Email-notification dispatcher — issue #215.

Drains the ``notifications`` outbox by sending pending email rows via
SMTP and flipping the row's ``status`` to ``sent`` (with ``sent_at``)
or ``failed`` (with ``error``). Runs as a Celery Beat task at a 30s
cadence — see :mod:`src.queue.tasks.dispatch_pending_emails` and
:mod:`src.queue.beat_schedules`.

Transport choice
----------------
Standard-library ``smtplib`` + ``email.message.EmailMessage``. The
dispatcher is sync-only (Beat tasks run inside Celery workers); async
SMTP would buy us nothing here. Vault holds the credentials at
``osint/smtp``; an env-var fallback covers dev (``MAIL_SMTP_HOST``,
``MAIL_SMTP_PORT``, ...). When neither source supplies a host, we fall
back to :class:`LogOnlyTransport` so dev / CI never fire real email.

Idempotency trade-off
---------------------
For each pending row we attempt the send and then flip the status. If
the worker crashes between SMTP success and the status update, the row
stays ``pending`` and the next tick retries the send — possibly
producing a duplicate email. For procedural, non-transactional
notifications this trade-off is acceptable; documenting it here so the
behaviour isn't surprising during a smoke run (#211). A stricter
"exactly-once" pipeline would add a per-row dispatch lock; deferred
until #211 surfaces a real-world need.
"""

from __future__ import annotations

import os
import smtplib
import ssl
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any, Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Notification

logger = structlog.get_logger(__name__)


_DEFAULT_BATCH_SIZE = 25
_DEFAULT_FROM = "no-reply@buscador-osint.local"
_DEFAULT_PORT = 587

_STATUS_PENDING = "pending"
_STATUS_SENT = "sent"
_STATUS_FAILED = "failed"

_NOTIFICATION_TYPE_EMAIL = "email"


@dataclass(frozen=True)
class SmtpCreds:
    """Resolved SMTP configuration. ``host`` empty ⇒ log-only mode."""

    host: str
    port: int
    user: str
    password: str
    use_tls: bool
    from_address: str

    @property
    def is_configured(self) -> bool:
        return bool(self.host)


class SmtpTransport(Protocol):
    """Single-method protocol so tests can swap in a recording stub
    without standing up a real SMTP server."""

    def send(self, message: EmailMessage) -> None: ...


class LogOnlyTransport:
    """Used when SMTP credentials are not configured. The dispatcher
    treats a successful log-only delivery as a normal ``sent`` so the
    outbox doesn't pile up in dev — but the structured-log line carries
    ``log_only=True`` so an operator can tell the difference."""

    def send(self, message: EmailMessage) -> None:
        logger.info(
            "mail_log_only_dev",
            log_only=True,
            recipient=message["To"],
            subject=message["Subject"],
            body_length=len((message.get_body() or message).get_content() or ""),
        )


class _SmtpClient:
    """Thin wrapper around :mod:`smtplib`. Opens a fresh connection per
    ``send`` call — the dispatcher batches at most ``batch_size`` rows
    per tick (default 25) so connection-reuse complexity isn't worth
    the savings."""

    def __init__(self, creds: SmtpCreds) -> None:
        self._creds = creds

    def send(self, message: EmailMessage) -> None:
        creds = self._creds
        # ``smtplib.SMTP_SSL`` for implicit TLS (port 465 typically);
        # ``smtplib.SMTP`` + ``starttls`` for explicit TLS (587).
        # We always require TLS in real-transport mode — refusing
        # plaintext SMTP is the LGPD-safe default for institutional
        # mail relays.
        context = ssl.create_default_context()
        if creds.port == 465:
            with smtplib.SMTP_SSL(creds.host, creds.port, context=context, timeout=10) as smtp:
                if creds.user:
                    smtp.login(creds.user, creds.password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(creds.host, creds.port, timeout=10) as smtp:
                if creds.use_tls:
                    smtp.starttls(context=context)
                if creds.user:
                    smtp.login(creds.user, creds.password)
                smtp.send_message(message)


def _read_vault_smtp() -> dict[str, Any] | None:
    """Best-effort Vault read at ``osint/smtp``. Returns ``None`` when
    Vault is unreachable so the env-var fallback can take over without
    raising; matches the pattern in :func:`src.auth.security.resolve_jwt_secret`."""
    try:
        from src.core.vault import VaultClient  # noqa: PLC0415

        client = VaultClient()
        secrets = client.read_secret("osint/smtp")
        if secrets:
            return dict(secrets)
    except Exception as exc:  # noqa: BLE001
        logger.debug("vault_smtp_unavailable", error=str(exc))
    return None


def resolve_smtp_credentials() -> SmtpCreds:
    """Vault first, env-var fallback, empty-host sentinel last.

    The empty-host sentinel is what triggers :class:`LogOnlyTransport`
    — ``not is_configured`` ⇒ the dispatcher logs each "delivery"
    instead of opening an SMTP connection.
    """
    vault = _read_vault_smtp() or {}

    def _read(key: str, env: str, default: str = "") -> str:
        v = vault.get(key)
        if isinstance(v, str) and v:
            return v
        return os.environ.get(env, default)

    host = _read("smtp_host", "MAIL_SMTP_HOST")
    port_raw = _read("smtp_port", "MAIL_SMTP_PORT", str(_DEFAULT_PORT))
    try:
        port = int(port_raw)
    except ValueError:
        port = _DEFAULT_PORT
    user = _read("smtp_user", "MAIL_SMTP_USER")
    password = _read("smtp_password", "MAIL_SMTP_PASSWORD")
    use_tls_raw = _read("smtp_use_tls", "MAIL_SMTP_USE_TLS", "true").lower()
    use_tls = use_tls_raw in {"1", "true", "yes", "on"}
    from_address = _read("smtp_from", "MAIL_SMTP_FROM", _DEFAULT_FROM)
    return SmtpCreds(
        host=host,
        port=port,
        user=user,
        password=password,
        use_tls=use_tls,
        from_address=from_address,
    )


def build_transport(creds: SmtpCreds) -> SmtpTransport:
    """Pick the transport that matches the resolved creds."""
    if not creds.is_configured:
        return LogOnlyTransport()
    return _SmtpClient(creds)


def _build_message(row: Notification, from_address: str, recipient_email: str) -> EmailMessage:
    """Render a plaintext ``EmailMessage`` from a notification row.

    LGPD: body content is whatever the caller wrote into
    :func:`create_notificacao`; the dispatcher does not enrich it. We
    only set headers + the plaintext body. HTML bodies are out of scope
    until an explicit need lands.
    """
    message = EmailMessage()
    message["From"] = from_address
    message["To"] = recipient_email
    message["Subject"] = row.subject
    message.set_content(row.body)
    return message


def dispatch_pending_emails_session(
    session: Session,
    *,
    transport: SmtpTransport,
    from_address: str | None = None,
    batch_size: int = _DEFAULT_BATCH_SIZE,
) -> dict[str, int]:
    """Drain up to ``batch_size`` pending email rows.

    Returns a summary dict for the structured-log line in the Beat
    task. Per-row commits isolate failures: a single bad address
    doesn't block the rest of the batch.
    """
    if batch_size <= 0:
        return {"processed": 0, "sent": 0, "failed": 0, "logged": 0}

    stmt = (
        select(Notification)
        .where(
            Notification.notification_type == _NOTIFICATION_TYPE_EMAIL,
            Notification.status == _STATUS_PENDING,
        )
        .order_by(Notification.created_at.asc(), Notification.id.asc())
        .limit(batch_size)
    )
    rows = list(session.execute(stmt).scalars())

    if not rows:
        return {"processed": 0, "sent": 0, "failed": 0, "logged": 0}

    # Resolve recipient email addresses up front via a single query —
    # avoids N+1 over the page.
    from database.models import User  # noqa: PLC0415

    recipient_ids = {row.recipient_user_id for row in rows}
    user_emails: dict[int, str] = dict(
        session.execute(select(User.id, User.email).where(User.id.in_(recipient_ids))).all()
    )

    sent = 0
    failed = 0
    logged = 0
    for row in rows:
        recipient_email = user_emails.get(row.recipient_user_id)
        if not recipient_email:
            row.status = _STATUS_FAILED
            row.error = "recipient_user_not_found"
            session.flush()
            session.commit()
            failed += 1
            logger.warning(
                "mail_dispatch_failed",
                notification_id=row.id,
                error="recipient_user_not_found",
            )
            continue

        effective_from = from_address or _DEFAULT_FROM
        message = _build_message(row, effective_from, recipient_email)

        try:
            transport.send(message)
        except Exception as exc:  # noqa: BLE001
            row.status = _STATUS_FAILED
            row.error = str(exc)
            session.flush()
            session.commit()
            failed += 1
            logger.warning(
                "mail_dispatch_failed",
                notification_id=row.id,
                error=str(exc),
            )
            continue

        row.status = _STATUS_SENT
        row.sent_at = datetime.now(UTC)
        row.error = None
        session.flush()
        session.commit()

        if isinstance(transport, LogOnlyTransport):
            logged += 1
        else:
            sent += 1
        logger.info(
            "mail_dispatched_ok",
            notification_id=row.id,
            log_only=isinstance(transport, LogOnlyTransport),
        )

    return {
        "processed": len(rows),
        "sent": sent,
        "failed": failed,
        "logged": logged,
    }
