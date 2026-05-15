"""Unit tests for the notification service (issue #92).

In-memory SQLite session — the service relies only on basic CRUD plus the
``status`` discriminator; SQLite handles both faithfully.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Notification, User
from src.notification.service import (
    NotificacaoServiceError,
    NotificationNotFoundError,
    create_notificacao,
    get_notificacoes_pendentes,
    marcar_como_lida,
)

pytestmark = pytest.mark.unit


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


def _make_user(db: Session, *, email: str = "investigator@example.com") -> User:
    user = User(
        name="Investigator",
        email=email,
        password_hash="placeholder",
        role="INVESTIGATOR",
        status="active",
    )
    db.add(user)
    db.flush()
    return user


class TestCreateNotificacao:
    def test_persists_with_pending_status(self, db: Session) -> None:
        user = _make_user(db)

        row = create_notificacao(
            db,
            id_destinatario=user.id,
            tipo="in_app",
            assunto="Dossier ready",
            corpo="Your dossier #42 has finished generating.",
        )

        assert row.id is not None
        assert row.recipient_user_id == user.id
        assert row.notification_type == "in_app"
        assert row.subject == "Dossier ready"
        assert row.body == "Your dossier #42 has finished generating."
        assert row.status == "pending"
        assert row.sent_at is None
        assert row.error is None

    def test_rejects_invalid_type(self, db: Session) -> None:
        user = _make_user(db)

        with pytest.raises(NotificacaoServiceError, match="invalid_type"):
            create_notificacao(
                db,
                id_destinatario=user.id,
                tipo="sms",  # not in the allow-list
                assunto="...",
                corpo="...",
            )


class TestGetNotificacoesPendentes:
    def test_returns_only_pending_for_recipient(self, db: Session) -> None:
        alice = _make_user(db, email="alice@example.com")
        bob = _make_user(db, email="bob@example.com")

        n1 = create_notificacao(db, id_destinatario=alice.id, tipo="in_app", assunto="A1", corpo="...")
        n2 = create_notificacao(db, id_destinatario=alice.id, tipo="in_app", assunto="A2", corpo="...")
        # Bob's pending — must not surface in Alice's list.
        create_notificacao(db, id_destinatario=bob.id, tipo="in_app", assunto="B1", corpo="...")
        # Alice's already-read notification — excluded.
        marcar_como_lida(db, n1.id)

        pendentes = get_notificacoes_pendentes(db, alice.id)

        assert [n.id for n in pendentes] == [n2.id]

    def test_orders_newest_first(self, db: Session) -> None:
        user = _make_user(db)

        first = create_notificacao(db, id_destinatario=user.id, tipo="in_app", assunto="first", corpo="...")
        second = create_notificacao(db, id_destinatario=user.id, tipo="in_app", assunto="second", corpo="...")
        third = create_notificacao(db, id_destinatario=user.id, tipo="in_app", assunto="third", corpo="...")

        pendentes = get_notificacoes_pendentes(db, user.id)

        assert [n.id for n in pendentes] == [third.id, second.id, first.id]

    def test_empty_when_no_pending(self, db: Session) -> None:
        user = _make_user(db)

        assert get_notificacoes_pendentes(db, user.id) == []


class TestMarcarComoLida:
    def test_flips_pending_to_read(self, db: Session) -> None:
        user = _make_user(db)
        row = create_notificacao(db, id_destinatario=user.id, tipo="in_app", assunto="x", corpo="...")

        result = marcar_como_lida(db, row.id)

        assert result.id == row.id
        assert result.status == "read"
        # Persisted on the same row, not a copy.
        refetched = db.get(Notification, row.id)
        assert refetched is not None
        assert refetched.status == "read"

    def test_idempotent_on_already_read(self, db: Session) -> None:
        user = _make_user(db)
        row = create_notificacao(db, id_destinatario=user.id, tipo="in_app", assunto="x", corpo="...")
        marcar_como_lida(db, row.id)

        # Second call must not raise and must keep the row as read.
        result = marcar_como_lida(db, row.id)

        assert result.status == "read"

    def test_leaves_dispatch_states_untouched(self, db: Session) -> None:
        # A row that came in via the email/webhook dispatch path with status=sent
        # is not an inbox item; mark-as-read must be a no-op on that row.
        user = _make_user(db)
        row = Notification(
            recipient_user_id=user.id,
            notification_type="email",
            subject="x",
            body="...",
            status="sent",
        )
        db.add(row)
        db.flush()

        result = marcar_como_lida(db, row.id)

        assert result.status == "sent"

    def test_raises_when_id_missing(self, db: Session) -> None:
        with pytest.raises(NotificationNotFoundError, match="not_found"):
            marcar_como_lida(db, 99999)
