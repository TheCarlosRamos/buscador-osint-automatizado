"""Unit tests for :mod:`src.fonte.service` (issues #90 + #105).

In-memory SQLite. Covers: create + UNIQUE name violation, ordering by
priority then id, telemetry math + threshold transitions, toggle + missing
id error.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from database.connection import Base
from database.models import Source
from src.fonte.service import (
    DuplicateSourceNameError,
    FonteServiceError,
    SourceNotFoundError,
    create_fonte,
    get_fontes_ativas,
    toggle_status_fonte,
    update_telemetria_fonte,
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


class TestCreateFonte:
    def test_persists_with_defaults(self, db: Session) -> None:
        row = create_fonte(db, {"name": "Receita Federal scraper", "type": "registry"})

        assert row.id is not None
        assert row.name == "Receita Federal scraper"
        assert row.type == "registry"
        assert row.is_active is True
        assert row.priority == 0
        assert row.health_status == "UNKNOWN"
        assert row.total_attempts == 0
        assert row.total_successes == 0
        assert row.last_check_at is None

    def test_rejects_missing_required_fields(self, db: Session) -> None:
        with pytest.raises(FonteServiceError, match="missing_fields"):
            create_fonte(db, {"name": "x"})  # no type
        with pytest.raises(FonteServiceError, match="missing_fields"):
            create_fonte(db, {"type": "api"})  # no name

    def test_rejects_invalid_type(self, db: Session) -> None:
        with pytest.raises(FonteServiceError, match="invalid_type"):
            create_fonte(db, {"name": "weird", "type": "rss"})

    def test_rejects_duplicate_name(self, db: Session) -> None:
        create_fonte(db, {"name": "Twitter API", "type": "social"})
        with pytest.raises(DuplicateSourceNameError, match="duplicate_name"):
            create_fonte(db, {"name": "Twitter API", "type": "api"})

    def test_accepts_overrides(self, db: Session) -> None:
        row = create_fonte(
            db,
            {
                "name": "Important crawler",
                "type": "engine",
                "priority": 100,
                "is_active": False,
            },
        )
        assert row.priority == 100
        assert row.is_active is False


class TestGetFontesAtivas:
    def test_returns_only_active(self, db: Session) -> None:
        a = create_fonte(db, {"name": "a", "type": "api", "priority": 5})
        create_fonte(db, {"name": "b", "type": "api", "priority": 1, "is_active": False})

        result = get_fontes_ativas(db)

        assert [r.id for r in result] == [a.id]

    def test_orders_by_priority_then_id(self, db: Session) -> None:
        # Insert out of order: priority 5, 1, 1, 3.
        a = create_fonte(db, {"name": "a", "type": "api", "priority": 5})
        b = create_fonte(db, {"name": "b", "type": "api", "priority": 1})
        c = create_fonte(db, {"name": "c", "type": "api", "priority": 1})
        d = create_fonte(db, {"name": "d", "type": "api", "priority": 3})

        result = get_fontes_ativas(db)

        # Expect: priority 1 (b before c by id), priority 3 (d), priority 5 (a).
        assert [r.id for r in result] == [b.id, c.id, d.id, a.id]

    def test_empty_when_all_inactive(self, db: Session) -> None:
        create_fonte(db, {"name": "x", "type": "api", "is_active": False})
        assert get_fontes_ativas(db) == []


class TestUpdateTelemetriaFonte:
    def test_first_call_avoids_div_by_zero(self, db: Session) -> None:
        row = create_fonte(db, {"name": "fresh", "type": "api"})

        update_telemetria_fonte(db, row.id, sucesso=True, tempo_ms=120)

        assert row.total_attempts == 1
        assert row.total_successes == 1
        assert row.success_rate == 1.0
        assert row.avg_latency_ms == 120
        # 1 sample < _MIN_SAMPLES (5) — health stays UNKNOWN.
        assert row.health_status == "UNKNOWN"
        assert row.last_check_at is not None

    def test_running_mean_latency(self, db: Session) -> None:
        row = create_fonte(db, {"name": "fresh", "type": "api"})

        # Latencies 100, 200, 300 -> mean 200.
        update_telemetria_fonte(db, row.id, sucesso=True, tempo_ms=100)
        update_telemetria_fonte(db, row.id, sucesso=True, tempo_ms=200)
        update_telemetria_fonte(db, row.id, sucesso=True, tempo_ms=300)

        assert row.avg_latency_ms == 200

    def test_transitions_active_when_min_samples_with_high_rate(self, db: Session) -> None:
        row = create_fonte(db, {"name": "high", "type": "api"})

        for _ in range(5):
            update_telemetria_fonte(db, row.id, sucesso=True, tempo_ms=10)

        assert row.total_attempts == 5
        assert row.success_rate == 1.0
        assert row.health_status == "ACTIVE"

    def test_transitions_degraded_when_below_50_pct(self, db: Session) -> None:
        row = create_fonte(db, {"name": "wobbly", "type": "api"})

        # 5 attempts: 2 successes -> rate 0.40 (< 0.50, >= 0.20) -> DEGRADED.
        for sucesso in (True, True, False, False, False):
            update_telemetria_fonte(db, row.id, sucesso=sucesso, tempo_ms=50)

        assert row.success_rate == 0.4
        assert row.health_status == "DEGRADED"

    def test_transitions_broken_when_below_20_pct(self, db: Session) -> None:
        row = create_fonte(db, {"name": "down", "type": "api"})

        # 10 attempts, 1 success -> rate 0.10 -> BROKEN.
        for i in range(10):
            update_telemetria_fonte(db, row.id, sucesso=(i == 0), tempo_ms=50)

        assert row.success_rate == 0.1
        assert row.health_status == "BROKEN"

    def test_stays_unknown_below_min_samples_even_on_failure(self, db: Session) -> None:
        # Single failure at attempt #1 must not flip the row to BROKEN —
        # the threshold logic requires _MIN_SAMPLES samples first.
        row = create_fonte(db, {"name": "lone-fail", "type": "api"})

        update_telemetria_fonte(db, row.id, sucesso=False, tempo_ms=50)

        assert row.health_status == "UNKNOWN"
        assert row.success_rate == 0.0

    def test_rejects_negative_latency(self, db: Session) -> None:
        row = create_fonte(db, {"name": "x", "type": "api"})
        with pytest.raises(FonteServiceError, match="negative_latency"):
            update_telemetria_fonte(db, row.id, sucesso=True, tempo_ms=-5)

    def test_raises_when_id_missing(self, db: Session) -> None:
        with pytest.raises(SourceNotFoundError, match="not_found"):
            update_telemetria_fonte(db, 99999, sucesso=True, tempo_ms=10)

    def test_writes_failure_reason_on_failure(self, db: Session) -> None:
        # Issue #188 — the dashboard surfaces last_failure_reason; the
        # writer is what populates it. Failure path must persist the
        # provided reason verbatim (subject to length cap, asserted
        # below).
        row = create_fonte(db, {"name": "x", "type": "api"})

        update_telemetria_fonte(
            db,
            row.id,
            sucesso=False,
            tempo_ms=2500,
            motivo_falha="HTTP 503 from upstream registry",
        )

        assert row.last_failure_reason == "HTTP 503 from upstream registry"

    def test_clears_failure_reason_on_success(self, db: Session) -> None:
        # Acceptance criterion: after a subsequent success, the cell clears.
        row = create_fonte(db, {"name": "x", "type": "api"})
        update_telemetria_fonte(
            db,
            row.id,
            sucesso=False,
            tempo_ms=2500,
            motivo_falha="HTTP 503 from upstream registry",
        )
        assert row.last_failure_reason is not None

        update_telemetria_fonte(db, row.id, sucesso=True, tempo_ms=120)

        assert row.last_failure_reason is None

    def test_truncates_long_failure_reason(self, db: Session) -> None:
        # Stack traces must not balloon the column. 500 char cap.
        row = create_fonte(db, {"name": "x", "type": "api"})

        update_telemetria_fonte(
            db,
            row.id,
            sucesso=False,
            tempo_ms=10,
            motivo_falha="x" * 5000,
        )

        assert row.last_failure_reason is not None
        assert len(row.last_failure_reason) == 500

    def test_failure_without_reason_leaves_column_unchanged(self, db: Session) -> None:
        # Older callers that don't pass motivo_falha shouldn't wipe out a
        # previously-recorded reason on a subsequent failure — the column
        # only flips on (a) a fresh failure WITH a reason, or (b) any
        # success.
        row = create_fonte(db, {"name": "x", "type": "api"})
        update_telemetria_fonte(db, row.id, sucesso=False, tempo_ms=10, motivo_falha="rate-limited")

        update_telemetria_fonte(db, row.id, sucesso=False, tempo_ms=10)

        assert row.last_failure_reason == "rate-limited"

    def test_success_call_ignores_provided_failure_reason(self, db: Session) -> None:
        # A successful scrape, by construction, has no failure reason.
        # Defensive: even if a caller passes one, we drop it.
        row = create_fonte(db, {"name": "x", "type": "api"})

        update_telemetria_fonte(
            db,
            row.id,
            sucesso=True,
            tempo_ms=120,
            motivo_falha="should be ignored",
        )

        assert row.last_failure_reason is None


class TestToggleStatusFonte:
    def test_disables_active(self, db: Session) -> None:
        row = create_fonte(db, {"name": "x", "type": "api"})
        assert row.is_active is True

        result = toggle_status_fonte(db, row.id, ativa=False)

        assert result.id == row.id
        assert result.is_active is False
        # Persisted on the same row.
        refetched = db.get(Source, row.id)
        assert refetched is not None
        assert refetched.is_active is False

    def test_re_enables_inactive(self, db: Session) -> None:
        row = create_fonte(db, {"name": "x", "type": "api", "is_active": False})

        result = toggle_status_fonte(db, row.id, ativa=True)

        assert result.is_active is True

    def test_raises_when_id_missing(self, db: Session) -> None:
        with pytest.raises(SourceNotFoundError, match="not_found"):
            toggle_status_fonte(db, 99999, ativa=False)
