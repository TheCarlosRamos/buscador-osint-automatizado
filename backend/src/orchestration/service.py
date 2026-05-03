"""Search orchestration service — issue #21.

Single entry point :func:`start_search` that does the steps the
acceptance criteria mandate, in this order:

1. Validate CPF + inquiry-number (typed errors mapped to 422 / 404 by
   the router).
2. Acquire a rate-limit slot (raises :class:`RateLimitExceeded` →
   429).
3. Write the audit row BEFORE any Celery task is dispatched. This is
   what gives investigators a forensic trail even when the downstream
   pipeline crashes — the search was authorised; whether it produced
   results is a separate question.
4. Persist the ``Search`` + ``SearchCriterion`` rows atomically via
   :func:`investigacao.create_busca` (already merged for #72).
5. Flip ``Search.status`` to ``"dispatched"`` so the polling endpoint
   reflects the orchestrator's view.
6. Publish ``SEARCH_STARTED`` so the SSE stream surfaces immediately.
7. Hand off to the existing ETL Celery chain so the lifecycle events
   (ETL_STARTED / ETL_COMPLETED) flow naturally.

The actual scraper-fan-out integration belongs to a follow-up issue
(the scrapers live in ``web_crawlers_/`` and need a separate
contract). For #21 the orchestrator dispatches the existing ETL chain
over a stub :class:`ScraperResult` — this is enough to drive the
lifecycle events and give the frontend something to subscribe to.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.orm import Session

from database.models import Search, User
from src.audit import record_audit
from src.events import EventType, publish_event
from src.events.kafka import KafkaEventPublisher
from src.investigacao import create_busca
from src.orchestration.rate_limiter import (
    ConcurrencyRateLimiter,
    RateLimitExceeded,
)
from src.orchestration.validators import (
    InvalidCPFError,
    InvalidInquiryNumberError,
    validate_cpf,
    validate_inquiry_number,
)

logger = structlog.get_logger(__name__)


__all__ = [
    "InvalidCPFError",
    "InvalidInquiryNumberError",
    "OrchestrationError",
    "RateLimitExceeded",
    "UnknownInquiryError",
    "start_search",
]


class OrchestrationError(ValueError):
    """Base for orchestrator-level domain errors. Inherits ``ValueError``
    so existing callers with broad ``except ValueError`` keep working."""


class UnknownInquiryError(OrchestrationError):
    """Raised when no inquiry matches the validated number. The
    orchestrator surfaces this as 404 (rather than 422) so the client
    can distinguish a malformed number from a missing one."""


def start_search(
    db: Session,
    *,
    user: User,
    cpf: str,
    inquiry_number: str,
    criterios: list[dict[str, Any]],
    rate_limiter: ConcurrencyRateLimiter,
    publisher: KafkaEventPublisher | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    dispatcher: object | None = None,
) -> tuple[int, int]:
    """Dispatch a new search and return ``(search_id, in_flight_count)``.

    ``in_flight_count`` is the number of concurrent searches the caller
    now has running, including this one. It's surfaced to the caller so
    the API response can include it; supervisors/admins always get ``0``.

    ``dispatcher`` is an injection seam: in production it points at
    ``src.queue.etl_tasks.run_pipeline`` (so the orchestrator hands the
    search off to the existing ETL chain). Tests pass a recording
    stub. ``None`` skips dispatch entirely — useful when the caller
    wants the orchestration side-effects (audit, rate limit, Search
    row, SEARCH_STARTED event) without firing Celery.
    """
    # 1. Validate. Typed errors propagate to the router.
    canonical_cpf = validate_cpf(cpf)
    canonical_inquiry = validate_inquiry_number(inquiry_number)

    role = user.role.value if hasattr(user.role, "value") else str(user.role)

    # 2. Rate-limit slot. Released in the caller-managed transaction
    # boundary; for now we hold it for the duration of dispatch and
    # release immediately on failure. PR 4 will add a watchdog that
    # drops abandoned slots after the search completes.
    in_flight = rate_limiter.acquire(user.id, role)

    try:
        # 3. Audit BEFORE dispatch. Gives investigators a forensic trail
        # even when the downstream pipeline crashes. Includes the IP /
        # UA from the request context so the trail is complete.
        details_audit: dict[str, Any] = {
            "inquiry_number": canonical_inquiry,
            "cpf_last_4": canonical_cpf[-4:],  # don't log the full CPF
            "criteria_count": len(criterios),
            "role": role,
        }
        record_audit(
            db,
            actor=f"user:{user.id}",
            action="search.orchestrate.dispatch",
            target_table="searches",
            target_id=None,  # not yet — Search row hasn't been created
            user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            details=details_audit,
        )

        # 4. Look up the inquiry. ``investigacao.create_busca`` already
        # raises UnknownInquiryError on a missing row; we re-raise our
        # own type so the router can map it cleanly.
        from database.models import Inquiry  # noqa: PLC0415

        inquiry = db.query(Inquiry).filter(Inquiry.code == canonical_inquiry).one_or_none()
        if inquiry is None:
            raise UnknownInquiryError(f"inquiry not found for number {canonical_inquiry}")

        # Forward the full criteria list (CPF goes in as a criterion so
        # downstream code has a uniform structured search shape).
        criteria_with_cpf: list[dict[str, Any]] = [
            {"criterion_type": "cpf", "criterion_value": canonical_cpf},
            *criterios,
        ]
        search = create_busca(
            db,
            id_usuario=user.id,
            id_inquerito=inquiry.id,
            criterios=criteria_with_cpf,
        )

        # 5. Mark dispatched. The polling endpoint surfaces this so a
        # client that hits /api/searches/{id}/status sees the orchestrator
        # has handed off to the worker chain.
        search.status = "dispatched"
        db.flush()

        # 6. Publish SEARCH_STARTED so any SSE subscriber (#18) sees
        # the lifecycle begin without polling.
        publish_event(
            publisher,
            event_type=EventType.SEARCH_STARTED,
            search_id=search.id,
            user_id=user.id,
            details={
                "inquiry_number": canonical_inquiry,
                "criteria_count": len(criteria_with_cpf),
                "role": role,
            },
        )

        # Commit the orchestration state before dispatching to Celery.
        # Workers run in a separate process and need to see the Search
        # row when they pull the task off Redis.
        db.commit()

        # 7. Hand off to Celery. ``dispatcher`` is a callable that
        # accepts the same dict shape :func:`run_pipeline` expects. We
        # inject a stub ScraperResult so the existing ETL pipeline can
        # run end-to-end against the new search; real scraper dispatch
        # is a follow-up.
        if dispatcher is not None:
            payload = _build_dispatch_payload(search, canonical_cpf, criterios)
            try:
                dispatcher(payload)
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "orchestrator_dispatch_failed",
                    search_id=search.id,
                    error=str(exc),
                )
                # The Search row already exists — the ETL won't run, but
                # the audit trail records that we tried.

        return search.id, in_flight

    except Exception:
        # Release the slot on any failure so a refused / failed dispatch
        # doesn't permanently consume one of the user's 10 slots.
        rate_limiter.release(user.id, role)
        raise


def _build_dispatch_payload(
    search: Search,
    cpf: str,
    criterios: list[dict[str, Any]],
) -> dict[str, Any]:
    """Stub :class:`ScraperResult` payload for the existing ETL chain.

    The real scraper integration writes this dict from inside a worker
    when it finishes pulling data from a source. Until that contract is
    wired up (separate follow-up), the orchestrator builds a minimal
    payload from the validated inputs so the lifecycle events flow.
    """
    return {
        "search_id": search.id,
        "inquiry_id": search.inquiry_id,
        "source": "orchestrator",
        "source_url": "internal://orchestrator",
        "scraped_at": datetime.now(UTC).isoformat(),
        "raw_payload": {
            "cpf": cpf,
            "criterios": criterios,
        },
        "media": [],
    }
