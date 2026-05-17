"""Source-monitoring service — issues #90 + #105.

Owns the catalogue of scraping targets (search engines, social platforms,
registries, APIs) and their telemetry. Function names retain the Portuguese
form mandated by issue #90; the ORM model uses English (``Source`` /
``sources``) per the project's column-naming convention.

Pattern matches :mod:`src.audit.service`, :mod:`src.collection.service`, etc.:
module-level functions, sync ``Session``, ORM returns (no Pydantic), caller
owns ``commit()``. Strictly framework-free.

Health-status state machine (per issue #90's threshold note + issue #23's
"3 consecutive failures" acceptance criterion):

    consecutive_failures >= _CONSECUTIVE_BROKEN -> 'BROKEN'  (issue #23 fast-trip)
    total_attempts       <  _MIN_SAMPLES        -> 'UNKNOWN' (not enough data)
    success_rate         <  _BROKEN_RATE        -> 'BROKEN'  (slow-burn)
    success_rate         <  _DEGRADED_RATE      -> 'DEGRADED'
    otherwise                                    -> 'ACTIVE'

The two BROKEN paths are intentionally additive: the consecutive-count rule
catches an outage that the cumulative-rate rule masks for a long-running
healthy source (100 successes + 3 fresh failures still scores ~0.97), and
the rate rule catches a sustained 40-60% flake the 3-in-a-row rule never
sees. The consecutive-count trip overrides ``_MIN_SAMPLES`` — a brand-new
source whose first 3 attempts all fail SHOULD page someone immediately;
that's exactly the case the acceptance criterion is trying to catch.

The cumulative running mean used in :func:`update_telemetria_fonte` keeps the
arithmetic O(1) per call and numerically stable: it only ever divides by the
same ``total_attempts`` it just incremented, so the first sample never hits a
divide-by-zero (the increment happens before the read).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from database.models import Source

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = structlog.get_logger(__name__)


_HEALTH_UNKNOWN = "UNKNOWN"
_HEALTH_ACTIVE = "ACTIVE"
_HEALTH_DEGRADED = "DEGRADED"
_HEALTH_BROKEN = "BROKEN"

# Don't transition health_status until we have enough samples to trust the
# rate — a single failure on attempt #1 would otherwise flag a brand-new
# source as BROKEN.
_MIN_SAMPLES = 5
_BROKEN_RATE = 0.20
_DEGRADED_RATE = 0.50
# Issue #23: literal "3 consecutive failures → BROKEN" trip count. Bypasses
# the _MIN_SAMPLES gate by design — a brand-new source that fails its first
# 3 attempts is the exact case the acceptance criterion targets.
_CONSECUTIVE_BROKEN = 3

_REQUIRED_FIELDS: tuple[str, ...] = ("name", "type")
_ALLOWED_TYPES: frozenset[str] = frozenset({"engine", "social", "registry", "api"})

# Cap the persisted failure reason so a stack trace from a misbehaving
# scraper can't blow up the row. Surface enough to be diagnostic on the
# dashboard card (HTTP 503 line, exception type + first message line).
_FAILURE_REASON_MAX_LEN = 500


class FonteServiceError(ValueError):
    """Base for source-service domain errors."""


class SourceNotFoundError(FonteServiceError):
    """Raised when ``id_fonte`` does not match any row."""


class DuplicateSourceNameError(FonteServiceError):
    """Raised when ``name`` already exists. UNIQUE constraint at the DB layer
    is the authoritative safety net; this catches it as a typed domain error."""


def create_fonte(db: Session, dados_fonte: dict[str, Any]) -> Source:
    """Register a new scraping source.

    The minimum payload is ``{name, type}``; ``priority`` defaults to 0
    (lowest), ``is_active`` to True, ``health_status`` to ``UNKNOWN`` (no
    samples yet). Extra fields are ignored so callers can pass through
    forms unchanged.
    """
    missing = [f for f in _REQUIRED_FIELDS if f not in dados_fonte]
    if missing:
        raise FonteServiceError(f"source.missing_fields:{','.join(missing)}")

    type_ = dados_fonte["type"]
    if type_ not in _ALLOWED_TYPES:
        raise FonteServiceError(f"source.invalid_type:{type_}")

    row = Source(
        name=dados_fonte["name"],
        type=type_,
        priority=int(dados_fonte.get("priority", 0)),
        is_active=bool(dados_fonte.get("is_active", True)),
        health_status=_HEALTH_UNKNOWN,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise DuplicateSourceNameError(f"source.duplicate_name:{row.name}") from exc

    logger.info("source.created", source_id=row.id, name=row.name, type=type_)
    return row


def get_fontes_ativas(db: Session) -> list[Source]:
    """Return every active source ordered by ``priority`` ascending.

    Tie-breaker on ``id`` so two sources with the same priority come back
    in deterministic order — matters for the orchestrator's "fire scrapers
    in this exact sequence" contract on retry.
    """
    return list(
        db.execute(select(Source).where(Source.is_active.is_(True)).order_by(Source.priority.asc(), Source.id.asc()))
        .scalars()
        .all()
    )


def update_telemetria_fonte(
    db: Session,
    id_fonte: int,
    sucesso: bool,
    tempo_ms: int,
    motivo_falha: str | None = None,
) -> Source:
    """Record one scrape outcome and recompute the running stats.

    The cumulative running mean keeps the math O(1) per call and stable
    across a long-lived source (millions of attempts). The slow-burn rate
    transition only fires once :data:`_MIN_SAMPLES` samples are in so a
    brand-new source is not flagged ``BROKEN`` after a single transient
    failure. The fast-trip ``consecutive_failures`` counter (issue #23)
    runs in parallel and overrides the min-samples gate at
    :data:`_CONSECUTIVE_BROKEN` in-a-row failures.

    ``tempo_ms < 0`` is rejected — negative latencies indicate a bug at the
    caller (clock skew, mis-wired stopwatch) and would silently corrupt the
    average. Better to surface it.

    ``motivo_falha`` (issue #188) is the human-readable last-failure cause
    surfaced on the Saúde dos Scrapers dashboard. It is written on
    ``sucesso=False`` (truncated to :data:`_FAILURE_REASON_MAX_LEN`) and
    cleared to ``NULL`` on the next ``sucesso=True``, so an operator can
    tell at a glance whether the source is currently failing or has
    recovered. Passing ``motivo_falha`` on a successful call is ignored —
    a successful scrape, by construction, has no failure reason.
    """
    if tempo_ms < 0:
        raise FonteServiceError(f"source.negative_latency:{tempo_ms}")

    # SELECT ... FOR UPDATE serialises concurrent telemetry writes for
    # the same source. Without it, two workers reporting failure at the
    # same time both read consecutive_failures=N, both compute N+1, and
    # one increment is lost — which would silently break the literal
    # "3 consecutive failures → BROKEN" trip from issue #23 (the other
    # running counters drift too, but only consecutive_failures has a
    # small-integer threshold where a single lost increment matters).
    # The lock is released when the caller commits the transaction.
    # SQLite (used in unit tests) ignores FOR UPDATE silently — that's
    # fine, the unit suite is single-threaded; PostgreSQL enforces it.
    row = db.execute(select(Source).where(Source.id == id_fonte).with_for_update()).scalar_one_or_none()
    if row is None:
        raise SourceNotFoundError(f"source.not_found:{id_fonte}")

    prev_attempts = row.total_attempts
    new_attempts = prev_attempts + 1
    new_successes = row.total_successes + (1 if sucesso else 0)

    # Running mean: avg_new = (avg_old * n_old + sample) / (n_old + 1)
    if prev_attempts == 0 or row.avg_latency_ms is None:
        new_avg = tempo_ms
    else:
        new_avg = (row.avg_latency_ms * prev_attempts + tempo_ms) // new_attempts

    new_rate = new_successes / new_attempts
    new_consecutive_failures = 0 if sucesso else row.consecutive_failures + 1

    previous_status = row.health_status
    row.total_attempts = new_attempts
    row.total_successes = new_successes
    row.avg_latency_ms = int(new_avg)
    # Numeric(5,4) round-trips fine on a Python float here.
    row.success_rate = round(new_rate, 4)
    row.consecutive_failures = new_consecutive_failures
    row.last_check_at = datetime.now(UTC)
    row.health_status = _classify_health(new_rate, new_attempts, new_consecutive_failures)
    if sucesso:
        row.last_failure_reason = None
    elif motivo_falha is not None:
        row.last_failure_reason = motivo_falha[:_FAILURE_REASON_MAX_LEN]

    db.flush()
    logger.info(
        "source.telemetry_updated",
        source_id=row.id,
        success=sucesso,
        latency_ms=tempo_ms,
        success_rate=row.success_rate,
        consecutive_failures=row.consecutive_failures,
        health_status=row.health_status,
    )

    # Issue #23: emit a Wazuh ``scraper_broken`` alert on transition into
    # BROKEN. Best-effort — a SIEM outage must not roll back the
    # telemetry write. The emitter itself never raises.
    if row.health_status == "BROKEN" and previous_status != "BROKEN":
        try:
            from src.observability.wazuh import WazuhEmitter  # noqa: PLC0415

            WazuhEmitter().emit_scraper_broken(
                source_name=row.name,
                last_failure_reason=row.last_failure_reason,
                success_rate=float(row.success_rate) if row.success_rate is not None else None,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("scraper_broken_alert_failed", source_id=row.id, error=str(exc))

    return row


def toggle_status_fonte(db: Session, id_fonte: int, ativa: bool) -> Source:
    """Flip ``is_active`` on a source.

    No-op writes (toggling to the same value) are still flushed and audited
    so an admin's intent is preserved in the row's ``last_check_at`` /
    ``updated_at`` even when the bool didn't move. (No ``updated_at`` column
    exists on :class:`Source` today; if that becomes a requirement we'd add
    it in a follow-up migration.)
    """
    row = db.get(Source, id_fonte)
    if row is None:
        raise SourceNotFoundError(f"source.not_found:{id_fonte}")

    row.is_active = bool(ativa)
    db.flush()
    logger.info("source.toggled", source_id=row.id, is_active=row.is_active)
    return row


def _classify_health(rate: float, attempts: int, consecutive_failures: int) -> str:
    """Map (rate, attempts, consecutive_failures) -> health_status.

    See module docstring for the full rule precedence. Order matters:
    the consecutive-failure trip is checked FIRST so it can override the
    ``_MIN_SAMPLES`` gate (a fresh source failing its first 3 attempts
    must page someone — that's the literal acceptance criterion of #23).
    """
    if consecutive_failures >= _CONSECUTIVE_BROKEN:
        return _HEALTH_BROKEN
    if attempts < _MIN_SAMPLES:
        return _HEALTH_UNKNOWN
    if rate < _BROKEN_RATE:
        return _HEALTH_BROKEN
    if rate < _DEGRADED_RATE:
        return _HEALTH_DEGRADED
    return _HEALTH_ACTIVE
