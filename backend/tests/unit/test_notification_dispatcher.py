"""Unit tests for :mod:`src.notification.dispatcher` — issue #215.

Recording stub for the SMTP transport so tests don't open real
sockets. Each test seeds the DB directly via ``Notification(...)`` +
``db.add`` to keep the fixture orthogonal to ``create_notificacao``
(which has its own coverage in ``test_notification_service.py``).
"""

from __future__ import annotations

from collections.abc import Iterator
from email.message import EmailMessage

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Notification, User
from src.notification.dispatcher import (
    LogOnlyTransport,
    SmtpCreds,
    build_transport,
    dispatch_pending_emails_session,
)


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=True, future=True)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _make_user(db: Session, *, email: str = "agent@example.com") -> User:
    user = User(
        name="Agent",
        email=email,
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    return user


def _make_pending(
    db: Session,
    user_id: int,
    *,
    notification_type: str = "email",
    subject: str = "Novo inquérito",
    body: str = "Conteúdo procedural",
) -> Notification:
    row = Notification(
        recipient_user_id=user_id,
        notification_type=notification_type,
        subject=subject,
        body=body,
        status="pending",
    )
    db.add(row)
    db.flush()
    return row


class _RecordingTransport:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.sent.append(message)


class _RaisingTransport:
    def __init__(self, error_message: str = "smtp_unreachable") -> None:
        self._error_message = error_message
        self.calls = 0

    def send(self, message: EmailMessage) -> None:
        self.calls += 1
        raise RuntimeError(self._error_message)


@pytest.mark.unit
class TestDispatchPendingEmails:
    def test_dispatches_pending_email_via_transport(self, db: Session):
        user = _make_user(db)
        row = _make_pending(db, user.id, subject="Hi", body="Body")
        db.commit()
        transport = _RecordingTransport()

        summary = dispatch_pending_emails_session(db, transport=transport)

        assert summary == {"processed": 1, "sent": 1, "failed": 0, "logged": 0}
        assert len(transport.sent) == 1
        sent_msg = transport.sent[0]
        assert sent_msg["To"] == "agent@example.com"
        assert sent_msg["Subject"] == "Hi"
        # Refresh row from DB and confirm status flip + sent_at populated.
        db.refresh(row)
        assert row.status == "sent"
        assert row.sent_at is not None
        assert row.error is None

    def test_failed_send_marks_row_failed_with_error(self, db: Session):
        user = _make_user(db)
        row = _make_pending(db, user.id)
        db.commit()
        transport = _RaisingTransport("connection refused")

        summary = dispatch_pending_emails_session(db, transport=transport)

        assert summary == {"processed": 1, "sent": 0, "failed": 1, "logged": 0}
        db.refresh(row)
        assert row.status == "failed"
        assert row.error == "connection refused"
        assert row.sent_at is None

    def test_log_only_transport_counts_as_logged(self, db: Session):
        """Empty SMTP creds → :class:`LogOnlyTransport` → row goes to
        ``sent`` but the summary's ``logged`` counter increments
        instead of ``sent`` so an operator can spot dev-mode runs."""
        user = _make_user(db)
        row = _make_pending(db, user.id)
        db.commit()
        creds = SmtpCreds(host="", port=587, user="", password="", use_tls=True, from_address="x@x")
        transport = build_transport(creds)
        assert isinstance(transport, LogOnlyTransport)

        summary = dispatch_pending_emails_session(db, transport=transport)

        assert summary == {"processed": 1, "sent": 0, "failed": 0, "logged": 1}
        db.refresh(row)
        assert row.status == "sent"

    def test_skips_non_email_notification_types(self, db: Session):
        user = _make_user(db)
        webhook = _make_pending(db, user.id, notification_type="webhook")
        in_app = _make_pending(db, user.id, notification_type="in_app")
        db.commit()
        transport = _RecordingTransport()

        summary = dispatch_pending_emails_session(db, transport=transport)

        assert summary["processed"] == 0
        assert transport.sent == []
        # Other-type rows untouched.
        db.refresh(webhook)
        db.refresh(in_app)
        assert webhook.status == "pending"
        assert in_app.status == "pending"

    def test_batch_size_limit(self, db: Session):
        user = _make_user(db)
        for i in range(5):
            _make_pending(db, user.id, subject=f"Subj {i}")
        db.commit()
        transport = _RecordingTransport()

        summary = dispatch_pending_emails_session(db, transport=transport, batch_size=3)

        assert summary == {"processed": 3, "sent": 3, "failed": 0, "logged": 0}
        assert len(transport.sent) == 3
        # Two rows still pending — they'll be picked up on the next tick.
        remaining = db.query(Notification).filter(Notification.status == "pending").count()
        assert remaining == 2

    def test_per_row_commit_isolation(self, db: Session):
        """Three pending rows; the middle one's transport raises. The
        first and third must still land as ``sent``; only the middle
        flips to ``failed``."""
        user = _make_user(db)
        row_a = _make_pending(db, user.id, subject="A")
        row_b = _make_pending(db, user.id, subject="B")
        row_c = _make_pending(db, user.id, subject="C")
        db.commit()

        class _SelectiveTransport:
            def __init__(self) -> None:
                self.calls = 0

            def send(self, message: EmailMessage) -> None:
                self.calls += 1
                if message["Subject"] == "B":
                    raise RuntimeError("only B fails")

        transport = _SelectiveTransport()
        summary = dispatch_pending_emails_session(db, transport=transport)

        assert summary == {"processed": 3, "sent": 2, "failed": 1, "logged": 0}
        db.refresh(row_a)
        db.refresh(row_b)
        db.refresh(row_c)
        assert row_a.status == "sent"
        assert row_b.status == "failed"
        assert row_b.error == "only B fails"
        assert row_c.status == "sent"

    def test_recipient_without_user_marks_failed(self, db: Session):
        """If the recipient FK doesn't resolve to a user (e.g. user
        was hard-deleted before dispatch), the row flips to ``failed``
        with a descriptive error rather than the SMTP transport blowing
        up on a missing ``To`` header."""
        # Don't seed a user; forge a row pointing at a missing FK.
        row = Notification(
            recipient_user_id=9999,
            notification_type="email",
            subject="Orphan",
            body="—",
            status="pending",
        )
        db.add(row)
        db.commit()
        transport = _RecordingTransport()

        summary = dispatch_pending_emails_session(db, transport=transport)

        assert summary == {"processed": 1, "sent": 0, "failed": 1, "logged": 0}
        db.refresh(row)
        assert row.status == "failed"
        assert row.error == "recipient_user_not_found"
        assert transport.sent == []

    def test_empty_outbox_short_circuits(self, db: Session):
        transport = _RecordingTransport()
        summary = dispatch_pending_emails_session(db, transport=transport)
        assert summary == {"processed": 0, "sent": 0, "failed": 0, "logged": 0}
        assert transport.sent == []
