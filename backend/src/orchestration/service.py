"""Search orchestration service — issue #21.

Single entry point :func:`start_search` that does the steps the
acceptance criteria mandate, in this order:

1. Validate CPF + inquiry-number (typed errors mapped to 422 by the
   router; an unknown inquiry-number is auto-created on first reference
   per #214, so there is no 404 path from the orchestrator).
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

import json
import os
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import AuditLog, Dossier, Inquiry, Search, SearchCriterion, Source, User
from src.audit import record_audit
from src.dossier import preparar_dados_para_relatorio
from src.events import EventType, publish_event
from src.events.kafka import KafkaEventPublisher
from src.investigation import create_busca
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
    "ResultsNotReadyError",
    "UnknownInquiryError",
    "UnknownSearchError",
    "get_search_results",
    "get_search_status",
    "handle_partial_completion",
    "list_searches",
    "maybe_mark_search_completed",
    "start_search",
]


class OrchestrationError(ValueError):
    """Base for orchestrator-level domain errors. Inherits ``ValueError``
    so existing callers with broad ``except ValueError`` keep working."""


class UnknownInquiryError(OrchestrationError):
    """Raised when no inquiry matches the validated number.

    Historically mapped to 404 by the router. Issue #214 changed
    ``start_search`` to auto-create the row on first reference so this
    exception is no longer thrown by the search-dispatch path. Kept for
    defensive use elsewhere (e.g. legacy callers, future read-only
    endpoints that don't want to mint inquiries on lookup).
    """


class UnknownSearchError(OrchestrationError):
    """Raised when ``search_id`` does not match any row. Maps to 404."""


class ResultsNotReadyError(OrchestrationError):
    """Raised when results are requested for a search that is still
    running. Maps to 409 (Conflict) so the client knows to keep polling
    rather than treating it as a permanent failure."""


# Statuses for which :func:`get_search_results` is willing to return
# data. ``running`` and ``dispatched`` are too early; ``failed`` means
# nothing landed; ``completed``, ``partial``, and ``approved`` are the happy paths.
_RESULTS_READY_STATUSES: frozenset[str] = frozenset({"completed", "partial", "approved"})


def start_search(
    db: Session,
    *,
    user: User,
    cpf: str | None,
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

    ``cpf`` is optional — see :class:`CreateSearchRequest`. When ``None``
    or blank, the orchestrator skips CPF validation and does **not**
    prepend a ``criterion_type='cpf'`` row. The schema-level validator
    has already guaranteed that at least one of {cpf, criterios[]} is
    populated, so the resulting Search row is never empty.

    ``dispatcher`` is an injection seam: in production it points at
    ``src.queue.etl_tasks.run_pipeline`` (so the orchestrator hands the
    search off to the existing ETL chain). Tests pass a recording
    stub. ``None`` skips dispatch entirely — useful when the caller
    wants the orchestration side-effects (audit, rate limit, Search
    row, SEARCH_STARTED event) without firing Celery.
    """
    # 1. Validate. Typed errors propagate to the router. CPF is only
    # validated when present; the schema's at-least-one rule guarantees
    # we still have *something* to dispatch even when CPF is absent.
    canonical_cpf = validate_cpf(cpf) if cpf and cpf.strip() else None
    canonical_inquiry = validate_inquiry_number(inquiry_number)

    role = user.role.value if hasattr(user.role, "value") else str(user.role)

    # 2. Rate-limit slot. Released in the caller-managed transaction
    # boundary; for now we hold it for the duration of dispatch and
    # release immediately on failure. PR 4 will add a watchdog that
    # drops abandoned slots after the search completes.
    in_flight = rate_limiter.acquire(user.id, role)

    try:
        # 3. Resolve the inquiry — implicitly create it on first reference
        # (issue #214). The investigator workflow has no separate "register
        # inquiry" step, and there's no PCDF ingestion job yet, so the
        # search-dispatch path mints the row when the code is unknown.
        # The UNIQUE constraint on ``Inquiry.code`` is the race guard for
        # two concurrent dispatches with the same new code; the
        # ``begin_nested()`` SAVEPOINT ensures the constraint violation
        # rolls back ONLY the implicit insert, not the whole search-create
        # transaction.
        from database.models import Inquiry  # noqa: PLC0415

        inquiry = db.query(Inquiry).filter(Inquiry.code == canonical_inquiry).one_or_none()
        implicit_create = inquiry is None
        if implicit_create:
            try:
                with db.begin_nested():
                    inquiry = Inquiry(code=canonical_inquiry, responsible_agent_id=user.id)
                    db.add(inquiry)
                    db.flush()
            except IntegrityError:
                # Concurrent dispatcher won the race; re-fetch and treat
                # as a normal lookup hit (no implicit-create audit row).
                inquiry = db.query(Inquiry).filter(Inquiry.code == canonical_inquiry).one()
                implicit_create = False
            if implicit_create:
                # Attribute the creation to the user who triggered it (not
                # the system-level actor ``create_inquerito`` would use)
                # so chain-of-custody stays intact for LGPD review.
                record_audit(
                    db,
                    actor=f"user:{user.id}",
                    action="inquiry.create_implicit",
                    target_table="inquiries",
                    target_id=inquiry.id,
                    user_id=user.id,
                    ip=ip,
                    user_agent=user_agent,
                    details={
                        "code": canonical_inquiry,
                        "via": "search.orchestrate.dispatch",
                        "role": role,
                    },
                )

                # Queue a confirmation email so the investigator has a
                # paper trail on their side that an inquiry was minted
                # under their identity (#215). The notification commits
                # together with the audit row + Search row a few lines
                # below; the Beat dispatcher
                # (``src.queue.tasks.dispatch_pending_emails``) drains
                # it on the next 30s tick.
                #
                # LGPD: body carries the user's display name (already
                # known to them), the procedural inquiry code, and a
                # frontend-relative path. NO CPF, NO search criteria,
                # NO personal data sourced from this dispatch.
                from src.notification import create_notificacao  # noqa: PLC0415

                create_notificacao(
                    db,
                    id_destinatario=user.id,
                    tipo="email",
                    assunto=f"Novo inquérito registrado: {canonical_inquiry}",
                    corpo=(
                        f"Olá {user.name},\n\n"
                        f"O inquérito {canonical_inquiry} foi registrado "
                        f"automaticamente durante uma busca que você "
                        f"iniciou no Buscador OSINT.\n\n"
                        f"Você pode consultar todos os seus inquéritos "
                        f"em /inquiries.\n\n"
                        f"-- Buscador OSINT (mensagem automática, não responda)"
                    ),
                )

        # 4. Persist the Search + criteria atomically. CPF, when present,
        # is forwarded as a structured criterion so downstream consumers
        # see a uniform shape regardless of whether the caller supplied
        # CPF as the top-level field or as a criterion.
        criteria_with_cpf: list[dict[str, Any]] = list(criterios)
        if canonical_cpf is not None:
            criteria_with_cpf.insert(0, {"criterion_type": "cpf", "criterion_value": canonical_cpf})
        search = create_busca(
            db,
            id_usuario=user.id,
            id_inquerito=inquiry.id,
            criterios=criteria_with_cpf,
        )

        # 5. Audit BEFORE Celery dispatch. The row carries the search id
        # so the status endpoint surfaces it on read. Includes the IP /
        # UA from the request context so the trail is complete. LGPD:
        # only the last 4 CPF digits land in the trail — never the full
        # number. When CPF is absent, the field is omitted (rather than
        # null) so the audit row stays minimal.
        details_audit: dict[str, Any] = {
            "inquiry_number": canonical_inquiry,
            "criteria_count": len(criterios),
            "role": role,
        }
        if canonical_cpf is not None:
            details_audit["cpf_last_4"] = canonical_cpf[-4:]
        record_audit(
            db,
            actor=f"user:{user.id}",
            action="search.orchestrate.dispatch",
            target_table="searches",
            target_id=search.id,
            user_id=user.id,
            ip=ip,
            user_agent=user_agent,
            details=details_audit,
        )

        # 7. Mark dispatched. The polling endpoint surfaces this so a
        # client that hits /api/searches/{id}/status sees the orchestrator
        # has handed off to the worker chain.
        search.status = "dispatched"
        db.flush()

        # 8. Publish SEARCH_STARTED so any SSE subscriber (#18) sees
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

        # 7. Fan out to one Celery task per matched scraper plugin (#197).
        #
        # Source-table-driven: workers register plugin metadata
        # (``supports`` / ``requires_role`` / ``needs_browser`` /
        # ``requires_residential_proxy``) on boot via
        # ``POST /api/internal/sources/{name}``; backend filters
        # :class:`Source` rows in pure SQL and dispatches via
        # ``celery_app.send_task`` so we never need to import the
        # workers' plugin registry (and the heavyweight scraper deps
        # behind it).
        #
        # ``dispatcher`` is preserved as a test-only injection seam:
        # production callers pass ``None`` so the real fan-out runs;
        # the orchestration unit tests can still inject a recording
        # stub to exercise the legacy single-payload path while we
        # transition the test suite.
        #
        # NOTE: per-request jitter delay already lives in
        # ``ProxyClient._apply_request_delay`` (SCRAPE_*_DELAY_MS env vars).
        # The fan-out staggers dispatch across plugins via a small
        # sleep between successive ``send_task`` calls so a single
        # residential exit IP isn't hammered by N parallel task
        # invocations for the same search.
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
        else:
            _fan_out_to_scrapers(
                db,
                search=search,
                criteria=criteria_with_cpf,
                role=role,
                publisher=publisher,
                ip=ip,
                user_agent=user_agent,
            )

        return search.id, in_flight

    except Exception:
        # Release the slot on any failure so a refused / failed dispatch
        # doesn't permanently consume one of the user's 10 slots.
        rate_limiter.release(user.id, role)
        raise


def _build_dispatch_payload(
    search: Search,
    cpf: str | None,
    criterios: list[dict[str, Any]],
) -> dict[str, Any]:
    """Stub :class:`ScraperResult` payload for the existing ETL chain.

    The real scraper integration writes this dict from inside a worker
    when it finishes pulling data from a source. Until that contract is
    wired up (separate follow-up), the orchestrator builds a minimal
    payload from the validated inputs so the lifecycle events flow.

    ``cpf`` is included only when present — workers that filter on it
    can branch on the key's presence rather than a sentinel.
    """
    raw_payload: dict[str, Any] = {"criterios": criterios}
    if cpf is not None:
        raw_payload["cpf"] = cpf
    return {
        "search_id": search.id,
        "inquiry_id": search.inquiry_id,
        "source": "orchestrator",
        "source_url": "internal://orchestrator",
        "scraped_at": datetime.now(UTC).isoformat(),
        "raw_payload": raw_payload,
        "media": [],
    }


# Stagger between successive ``send_task`` calls so a single residential
# exit IP isn't hammered by N parallel task invocations from the same
# search dispatch. Tunable via env so an operator can tighten the gap
# under known-good network conditions or stretch it during a degraded
# residential pool. Per-request pacing inside one scraper
# (``ProxyClient._apply_request_delay``) does not cover the case of N
# scrapers firing concurrently against different domains from the same
# exit IP — this stagger does.
_FANOUT_STAGGER_MS_DEFAULT = 75


def _fanout_stagger_seconds() -> float:
    raw = os.environ.get("ORCH_FANOUT_STAGGER_MS", str(_FANOUT_STAGGER_MS_DEFAULT))
    try:
        return max(0, int(raw)) / 1000.0
    except (TypeError, ValueError):
        return _FANOUT_STAGGER_MS_DEFAULT / 1000.0


def _fan_out_to_scrapers(
    db: Session,
    *,
    search: Search,
    criteria: list[dict[str, Any]],
    role: str,
    publisher: KafkaEventPublisher | None,
    ip: str | None,
    user_agent: str | None,
) -> None:
    """Dispatch ``run_scraper_plugin`` per (criterion × matched Source) pair.

    Source-table-driven fan-out (#197): filters ``Source`` rows by
    intent + role (so CPF-capable plugins are dropped for INVESTIGATOR
    callers — the LGPD warrant gate), routes browser plugins to the
    ``scrapers-headed`` queue, and writes a per-dispatch
    ``search.scraper_dispatched`` audit row so investigators can see
    which plugins actually ran.

    Multi-criterion fan-out (#229): a search with criteria
    ``[CPF, email, phone]`` runs the source-selection filter per
    criterion and emits one ``send_task`` per (matched-source, intent)
    pair. A plugin matching N criterion types receives N tasks (one
    per intent value) — that's the correct behavior because intent
    values differ between criteria (CPF=123, email=joe@ex.com).

    Stagger via Celery countdown (#230): instead of blocking the
    request thread with ``time.sleep``, every successive task carries
    a ``countdown=stagger_s * index`` so the broker holds them in the
    queue with the right ETA. ``POST /api/searches`` returns in
    constant time regardless of fan-out width.

    Health-status gate (#231): Sources marked ``BROKEN`` (and
    ``DEGRADED`` unless ``ORCH_FANOUT_INCLUDE_DEGRADED=true``) are
    dropped at fan-out and audited per-source as
    ``search.source_skipped_unhealthy`` so the operator dashboard can
    spot known-down plugins without running the search.

    Empty fan-out (no plugins matched ANY criterion's intent + role
    after the health gate): mark the search as ``completed``, audit
    ``search.no_plugins_matched``, and publish ``SEARCH_COMPLETED`` so
    SSE subscribers don't hang waiting for events that will never come.
    """
    from src.core.celery_app import app as celery_app  # noqa: PLC0415 - avoid circular at module load
    from src.scrapers.service import (  # noqa: PLC0415
        select_sources_for_query_with_health_audit,
    )

    # Per-criterion fan-out (#229): build the (Source, intent) pairs.
    # Skipped-unhealthy sources are tracked across criteria so the
    # audit doesn't double-count a source that matched multiple
    # criteria — a plugin marked BROKEN for NAME is also BROKEN for
    # EMAIL; one audit row per (search, source) is enough.
    dispatched: list[tuple[Source, dict[str, Any], str]] = []
    skipped_unhealthy_seen: dict[int, tuple[Source, list[str]]] = {}
    intent_types_seen: list[str] = []
    for criterion in criteria:
        intent_type = (criterion.get("criterion_type") or "").upper()
        if not intent_type:
            continue
        intent_value = criterion.get("criterion_value", "")
        intent_types_seen.append(intent_type)
        eligible, skipped_unhealthy = select_sources_for_query_with_health_audit(
            db,
            intent_type=intent_type,
            caller_role=role,
        )
        for source in eligible:
            intent: dict[str, Any] = {
                "type": intent_type,
                "value": intent_value,
                "search_id": search.id,
                "inquiry_id": search.inquiry_id,
            }
            dispatched.append((source, intent, intent_type))
        for source in skipped_unhealthy:
            entry = skipped_unhealthy_seen.get(source.id)
            if entry is None:
                skipped_unhealthy_seen[source.id] = (source, [intent_type])
            elif intent_type not in entry[1]:
                entry[1].append(intent_type)

    # Health-skip audits (#231) — one row per (search, unhealthy
    # source) regardless of how many criteria it matched. Carries the
    # ``health_status`` so the dashboard can group by reason.
    for source, intent_types in skipped_unhealthy_seen.values():
        record_audit(
            db,
            actor=f"user:{search.created_by}" if search.created_by else "system:orchestrator",
            action="search.source_skipped_unhealthy",
            target_table="searches",
            target_id=search.id,
            user_id=search.created_by,
            ip=ip,
            user_agent=user_agent,
            details={
                "plugin_name": source.name,
                "health_status": source.health_status,
                "intent_types": sorted(set(intent_types)),
            },
        )

    if not dispatched:
        # No plugins matched any criterion's intent + role after the
        # health gate. Don't leave the search hanging in ``dispatched``
        # — flip to ``completed`` and audit the empty fan-out so an
        # operator can spot a misconfigured registry or worker boot
        # registration failure while clients still get a clean terminal
        # state.
        search.status = "completed"
        db.flush()
        record_audit(
            db,
            actor=f"user:{search.created_by}" if search.created_by else "system:orchestrator",
            action="search.no_plugins_matched",
            target_table="searches",
            target_id=search.id,
            user_id=search.created_by,
            ip=ip,
            user_agent=user_agent,
            details={"intent_types": sorted(set(intent_types_seen)), "role": role},
        )
        publish_event(
            publisher,
            event_type=EventType.SEARCH_COMPLETED,
            search_id=search.id,
            user_id=search.created_by,
            details={
                "reason": "no_plugins_matched",
                "intent_types": sorted(set(intent_types_seen)),
                "role": role,
            },
        )
        logger.info(
            "orchestrator_no_plugins_matched",
            search_id=search.id,
            intent_types=sorted(set(intent_types_seen)),
            role=role,
        )
        return

    stagger_s = _fanout_stagger_seconds()
    for index, (source, intent, intent_type) in enumerate(dispatched):
        queue_name = "scrapers-headed" if source.needs_browser else "scrapers"
        # Countdown stagger (#230): the broker holds the task until
        # its ETA so the orchestrator returns in O(1) regardless of
        # fan-out width. First task fires immediately (countdown=0).
        countdown = stagger_s * index
        try:
            celery_app.send_task(
                "workers.scrapers.run_scraper_plugin",
                args=[source.name, intent],
                queue=queue_name,
                countdown=countdown,
            )
        except Exception as exc:  # noqa: BLE001
            # A broker-level failure should not poison the search row.
            # Log + audit + continue — other plugins may still dispatch.
            logger.error(
                "orchestrator_send_task_failed",
                search_id=search.id,
                plugin_name=source.name,
                error=str(exc),
            )
            record_audit(
                db,
                actor=f"user:{search.created_by}" if search.created_by else "system:orchestrator",
                action="search.scraper_dispatch_failed",
                target_table="searches",
                target_id=search.id,
                user_id=search.created_by,
                ip=ip,
                user_agent=user_agent,
                details={
                    "plugin_name": source.name,
                    "intent_type": intent_type,
                    "queue": queue_name,
                    "error": str(exc)[:256],
                },
            )
            continue

        record_audit(
            db,
            actor=f"user:{search.created_by}" if search.created_by else "system:orchestrator",
            action="search.scraper_dispatched",
            target_table="searches",
            target_id=search.id,
            user_id=search.created_by,
            ip=ip,
            user_agent=user_agent,
            details={
                "plugin_name": source.name,
                "intent_type": intent_type,
                "queue": queue_name,
                "countdown_s": countdown,
            },
        )


# Redis key pattern used by the (eventual) scraper workers to publish
# their per-worker status. Pattern: ``task:{search_id}:status:{name}``.
# The orchestrator's status endpoint just reads them; the scrapers
# write them as part of their workflow. Keeps the layout stable so
# the assignees' branch (web_crawlers_/) can fold in without rework.
_WORKER_STATUS_KEY_PREFIX = "task"
_WORKER_STATUS_KEY_SUFFIX = "status"
_WORKER_RUN_KEY_SUFFIX = "run"
_TERMINAL_WORKER_STATUSES = frozenset({"SUCCESS", "FAILURE"})


class _RedisReadProtocol:
    """Subset of redis-py used by the read-side endpoints."""

    def keys(self, pattern: str) -> list[bytes | str]: ...
    def get(self, name: str) -> bytes | str | None: ...


def _worker_status_pattern(search_id: int) -> str:
    return f"{_WORKER_STATUS_KEY_PREFIX}:{search_id}:{_WORKER_STATUS_KEY_SUFFIX}:*"


def _worker_run_pattern(search_id: int) -> str:
    return f"{_WORKER_STATUS_KEY_PREFIX}:{search_id}:{_WORKER_RUN_KEY_SUFFIX}:*"


def _worker_name_from_key(key: str | bytes, search_id: int) -> str:
    """Extract the trailing scraper-name segment from a status key."""
    raw = key.decode() if isinstance(key, bytes) else key
    prefix = f"{_WORKER_STATUS_KEY_PREFIX}:{search_id}:{_WORKER_STATUS_KEY_SUFFIX}:"
    return raw.removeprefix(prefix)


def _decode_worker_status(value: str | bytes | None) -> dict[str, Any]:
    """Decode a Redis status value to dict, tolerating partial payloads."""
    if value is None:
        return {}
    raw = value.decode() if isinstance(value, bytes) else value
    try:
        decoded = json.loads(raw)
    except (TypeError, ValueError):
        # Defensive: a malformed value shouldn't break the whole
        # endpoint. Surface it as a generic error status so the
        # operator notices.
        return {"status": "error", "raw": raw}
    if not isinstance(decoded, dict):
        return {"status": "error", "raw": raw}
    return decoded


def _worker_status_to_source_status(status: str | None) -> str:
    match status:
        case "SUCCESS":
            return "success"
        case "FAILURE":
            return "failed"
        case "RUNNING":
            return "pending"
        case _:
            return "pending"


def _source_summaries_from_workers(
    redis_client: _RedisReadProtocol | None,
    search_id: int,
) -> list[dict[str, Any]]:
    if redis_client is None:
        return []
    try:
        keys = list(redis_client.keys(_worker_status_pattern(search_id)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("orchestrator_redis_result_keys_failed", search_id=search_id, error=str(exc))
        return []

    summaries: list[dict[str, Any]] = []
    for key in keys:
        name = _worker_name_from_key(key, search_id)
        value = redis_client.get(key.decode() if isinstance(key, bytes) else key)
        worker = _decode_worker_status(value)
        status_value = str(worker.get("status") or "")
        summaries.append(
            {
                "nome": name,
                "name": name,
                "status": _worker_status_to_source_status(status_value),
                "total": int(worker.get("result_count") or 0),
                "resultados": [],
            }
        )
    return sorted(summaries, key=lambda item: str(item["nome"]).lower())


def _source_summaries_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Best-effort source summary when Redis worker counters are gone."""
    by_name: dict[str, dict[str, Any]] = {}

    for source in payload.get("sources") or []:
        name = str(source.get("name") or source.get("nome") or "(desconhecida)")
        by_name.setdefault(
            name,
            {
                "nome": name,
                "name": name,
                "status": source.get("status") or "pending",
                "total": 0,
                "resultados": [],
            },
        )

    for evidence in payload.get("evidences") or []:
        name = str(evidence.get("source") or "(desconhecida)")
        row = by_name.setdefault(
            name,
            {"nome": name, "name": name, "status": "success", "total": 0, "resultados": []},
        )
        row["total"] += 1

    for person in payload.get("persons") or []:
        for source in person.get("sources") or []:
            if not source:
                continue
            name = str(source)
            by_name.setdefault(
                name,
                {"nome": name, "name": name, "status": "success", "total": 0, "resultados": []},
            )

    return sorted(by_name.values(), key=lambda item: str(item["nome"]).lower())


def _count_audit_actions(db: Session, search_id: int, action: str) -> int:
    search_id_str = str(search_id)
    stmt = select(func.count(AuditLog.id)).where(
        AuditLog.action == action,
        (AuditLog.search_id == search_id)
        | ((AuditLog.entity_type == "searches") & (AuditLog.entity_id == search_id_str)),
    )
    return int(db.execute(stmt).scalar_one())


def _load_worker_runs(redis_client: _RedisReadProtocol, search_id: int) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    try:
        keys = list(redis_client.keys(_worker_run_pattern(search_id)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("orchestrator_redis_run_keys_failed", search_id=search_id, error=str(exc))
        return runs
    for key in keys:
        value = redis_client.get(key.decode() if isinstance(key, bytes) else key)
        decoded = _decode_worker_status(value)
        if decoded:
            runs.append(decoded)
    return runs


def maybe_mark_search_completed(
    db: Session,
    search_id: int,
    *,
    redis_client: _RedisReadProtocol | None = None,
    publisher: KafkaEventPublisher | None = None,
) -> bool:
    """Complete a search once every dispatched scraper has reached a terminal state.

    Scraper workers run outside the backend DB network, so they report
    per-run status through Redis via the internal API. ETL writes one
    ``etl.load`` audit row per ScraperResult. A search is complete when:

    - the search is still ``running``/``dispatched``;
    - all ``search.scraper_dispatched`` rows have a terminal worker run;
    - the number of completed ETL loads has caught up with the total
      successful result count reported by those runs.

    This keeps the timeout watchdog reserved for genuinely stuck
    searches instead of turning healthy completed searches into
    ``partial`` after five minutes.
    """
    if redis_client is None:
        return False

    search = db.get(Search, search_id)
    if search is None or search.status not in {"running", "dispatched"}:
        return False

    dispatched_count = _count_audit_actions(db, search_id, "search.scraper_dispatched")
    if dispatched_count <= 0:
        return False

    runs = _load_worker_runs(redis_client, search_id)
    terminal_runs = [run for run in runs if str(run.get("status")) in _TERMINAL_WORKER_STATUSES]
    if len(terminal_runs) < dispatched_count:
        return False

    expected_etl_loads = sum(
        int(run.get("result_count") or 0) for run in terminal_runs if str(run.get("status")) == "SUCCESS"
    )
    completed_etl_loads = _count_audit_actions(db, search_id, "etl.load")
    if completed_etl_loads < expected_etl_loads:
        return False

    search.status = "completed"
    db.flush()
    record_audit(
        db,
        actor="system:orchestration",
        action="search.completed",
        target_table="searches",
        target_id=search.id,
        ip=None,
        user_agent=None,
        details={
            "dispatched_scrapers": dispatched_count,
            "terminal_scrapers": len(terminal_runs),
            "expected_etl_loads": expected_etl_loads,
            "completed_etl_loads": completed_etl_loads,
        },
    )
    publish_event(
        publisher,
        event_type=EventType.SEARCH_COMPLETED,
        search_id=search.id,
        user_id=search.created_by,
        details={"partial": False},
    )

    # Auto-generate dossier with default RESTRICTED classification unless
    # one already exists for this search.
    _auto_generate_dossier(db, search.id, search.created_by, publisher)

    return True


def _auto_generate_dossier(
    db: Session,
    search_id: int,
    requested_by_user_id: int | None,
    publisher: KafkaEventPublisher | None,
) -> None:
    """Dispatch dossier generation automatically after a search completes.

    Skipped when a dossier already exists (idempotent) or when the
    Celery dispatcher is unavailable (test / smoke-test environments).
    """
    if os.environ.get("ORCHESTRATION_DISPATCH_DISABLED") == "1":
        return

    from database.models import Dossier  # noqa: PLC0415

    existing = (
        db.query(Dossier)
        .filter(
            Dossier.search_id == search_id,
            Dossier.is_latest_version.is_(True),
        )
        .first()
    )
    if existing is not None:
        return

    try:
        from src.queue.dossier_tasks import generate_dossier  # noqa: PLC0415
    except ImportError:
        return

    publish_event(
        publisher,
        event_type=EventType.DOSSIER_GENERATION_STARTED,
        search_id=search_id,
        user_id=requested_by_user_id,
        details={"classification": "RESTRICTED", "phase": "auto"},
    )

    def _dispatch(_session: Session) -> None:
        generate_dossier.delay(search_id, requested_by_user_id or 0, "RESTRICTED")

    from sqlalchemy import event  # noqa: PLC0415

    event.listen(db, "after_commit", _dispatch, once=True)


def get_search_status(
    db: Session,
    search_id: int,
    *,
    redis_client: _RedisReadProtocol | None = None,
    audit_limit: int = 50,
) -> dict[str, Any]:
    """Aggregate the orchestrator's view of a search.

    Returns a dict shaped as::

        {
            "search_id": int,
            "status": str,
            "fetched_at": iso8601,
            "workers": {<scraper_name>: {<status fields>}},
            "audit_trail": [{action, actor, created_at, payload}, ...],
        }

    ``workers`` keys come from Redis (``task:{search_id}:status:*``)
    populated by the scraper workers. When no per-worker keys exist
    (typical in tests, or before scraper integration lands) the dict is
    empty — the audit trail still tells the story.

    Raises :class:`UnknownSearchError` if the search id is unknown so
    the router can surface 404 cleanly.
    """
    search = db.get(Search, search_id)
    if search is None:
        raise UnknownSearchError(f"searches id={search_id} not found")

    workers: dict[str, dict[str, Any]] = {}
    if redis_client is not None:
        try:
            keys = list(redis_client.keys(_worker_status_pattern(search_id)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("orchestrator_redis_keys_failed", error=str(exc))
            keys = []
        for key in keys:
            name = _worker_name_from_key(key, search_id)
            value = redis_client.get(key.decode() if isinstance(key, bytes) else key)
            workers[name] = _decode_worker_status(value)

    # ``record_audit`` writes the search reference into
    # ``entity_type`` + ``entity_id`` (string columns) rather than the
    # typed ``search_id`` FK. Match on both shapes so older rows that
    # also populated ``search_id`` directly still surface — covers
    # forward-and-back compatibility with the audit-service evolution.
    search_id_str = str(search_id)
    audit_stmt = (
        select(AuditLog)
        .where(
            (AuditLog.search_id == search_id)
            | ((AuditLog.entity_type == "searches") & (AuditLog.entity_id == search_id_str))
        )
        .order_by(AuditLog.created_at.desc())
        .limit(audit_limit)
    )
    audit_trail = [
        {
            "action": row.action,
            "actor": row.actor,
            "created_at": row.created_at,
            "payload": row.payload,
        }
        for row in db.execute(audit_stmt).scalars()
    ]

    return {
        "search_id": search.id,
        "status": search.status,
        "fetched_at": datetime.now(UTC),
        "workers": workers,
        "audit_trail": audit_trail,
    }


def get_search_results(
    db: Session,
    search_id: int,
    *,
    redis_client: _RedisReadProtocol | None = None,
) -> dict[str, Any]:
    """Return aggregated results for a completed search.

    Raises :class:`UnknownSearchError` for missing rows and
    :class:`ResultsNotReadyError` for searches that are still running
    (router maps to 409). Composes
    :func:`src.dossier.preparar_dados_para_relatorio` so the response
    shape matches what the PDF engine consumes.

    Issue #56 — adds the ``persons`` array (with confidence scores)
    on the API response only. The dossier renderer reads from
    :func:`preparar_dados_para_relatorio` directly so its shape is
    untouched; the API wrapper is the right place to surface UI-only
    data the PDF doesn't need.
    """
    from src.persons import list_persons_for_search_results  # noqa: PLC0415

    search = db.get(Search, search_id)
    if search is None:
        raise UnknownSearchError(f"searches id={search_id} not found")

    if search.status not in _RESULTS_READY_STATUSES:
        raise ResultsNotReadyError(f"search {search_id} is still {search.status!r}; results not ready")

    payload = preparar_dados_para_relatorio(db, search_id)
    payload["status"] = search.status  # caller knows whether this is full or partial
    payload["persons"] = list_persons_for_search_results(db, search_id)
    payload["fontes"] = _source_summaries_from_workers(
        redis_client,
        search_id,
    ) or _source_summaries_from_payload(payload)
    return payload


def handle_partial_completion(
    db: Session,
    search_id: int,
    *,
    publisher: KafkaEventPublisher | None = None,
    timeout_seconds: int,
) -> Search | None:
    """Flip a stuck search to ``partial`` and broadcast SEARCH_COMPLETED.

    Idempotent: only transitions from ``running`` / ``dispatched`` to
    ``partial``. Returns the updated row, or ``None`` if the search
    doesn't exist or has already reached a terminal state. Used by the
    timeout watchdog (#21 §4) and exposed for tests.
    """
    search = db.get(Search, search_id)
    if search is None:
        return None
    if search.status not in {"running", "dispatched"}:
        # Already terminal — don't downgrade ``completed`` to ``partial``.
        return None

    previous_status = search.status
    search.status = "partial"
    db.flush()

    record_audit(
        db,
        actor="system:orchestration",
        action="search.partial_completion",
        target_table="searches",
        target_id=search.id,
        ip=None,
        user_agent=None,
        details={
            "from": previous_status,
            "timeout_seconds": timeout_seconds,
        },
    )

    publish_event(
        publisher,
        event_type=EventType.SEARCH_COMPLETED,
        search_id=search.id,
        details={
            "partial": True,
            "timeout_seconds": timeout_seconds,
        },
    )
    return search


# Backend ``Search.status`` lifecycle: ``running`` → ``dispatched`` →
# (``completed`` | ``partial`` | ``failed``). The list endpoint surfaces
# the raw value; the frontend maps it to user-facing copy. Filter input
# is validated against this set so a typo yields 422 rather than an
# empty list that looks like "no matches".
_VALID_SEARCH_STATUS_FILTERS: frozenset[str] = frozenset({"running", "dispatched", "completed", "partial", "failed"})


def list_searches(
    db: Session,
    *,
    requester_id: int,
    requester_role: str,
    requester_team_id: int | None = None,
    page: int = 1,
    page_size: int = 20,
    sort_direction: str = "desc",
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    inquiry_number: str | None = None,
    status_filter: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Paginated, RBAC-filtered search list (#176).

    RBAC scope mirrors :func:`src.dossier.service.list_dossiers` (#163):

    - ``INVESTIGATOR`` — only searches where ``Search.created_by == requester_id``.
    - ``SUPERVISOR`` — own + any search whose creator shares the
      requester's ``team_id``. SUPERVISOR with ``team_id=None`` falls
      back to own-only (defensive default — a misconfigured account
      never accidentally exposes other agents' work).
    - ``ADMINISTRATOR`` — all searches.

    Returns ``(items, total)`` shaped for :class:`SearchListItemResponse`
    plus the total row count for pagination metadata. Each item carries
    the dossier id (when one exists) so the frontend can render a
    deep-link to ``/dossiers/{id}``.
    """
    if page < 1 or page_size < 1 or page_size > 200:
        raise ValueError(f"invalid_pagination:page={page}, page_size={page_size}")

    where_clauses: list[Any] = []

    # RBAC scope (must mirror the dossier list rules so visibility stays
    # consistent across resource lists for the same role).
    if requester_role == "INVESTIGATOR":
        where_clauses.append(Search.created_by == requester_id)
    elif requester_role == "SUPERVISOR":
        if requester_team_id is None:
            where_clauses.append(Search.created_by == requester_id)
        else:
            where_clauses.append(or_(User.team_id == requester_team_id, Search.created_by == requester_id))
    # ADMINISTRATOR — no scope clause.

    if date_from is not None:
        where_clauses.append(Search.created_at >= date_from)
    if date_to is not None:
        where_clauses.append(Search.created_at <= date_to)
    if inquiry_number:
        where_clauses.append(Inquiry.code.ilike(f"%{inquiry_number}%"))
    if status_filter:
        # Validation belongs to the router (so the API can return a
        # typed 422); the service trusts the value but constrains it
        # with a defensive equality check anyway.
        where_clauses.append(Search.status == status_filter)

    count_stmt = (
        select(func.count(Search.id))
        .select_from(Search)
        .join(Inquiry, Inquiry.id == Search.inquiry_id, isouter=True)
        .join(User, User.id == Search.created_by, isouter=True)
        .where(*where_clauses)
    )
    total = int(db.execute(count_stmt).scalar_one())

    order = Search.created_at.asc() if sort_direction == "asc" else Search.created_at.desc()
    page_stmt = (
        select(Search, Inquiry, User.name, Dossier.id)
        .join(Inquiry, Inquiry.id == Search.inquiry_id, isouter=True)
        .join(User, User.id == Search.created_by, isouter=True)
        .join(
            Dossier,
            and_(Dossier.search_id == Search.id, Dossier.is_latest_version.is_(True)),
            isouter=True,
        )
        .where(*where_clauses)
        .order_by(order, Search.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )

    rows = db.execute(page_stmt).all()

    # Per-row criteria values. N+1 over a bounded page (≤200) — same
    # trade-off the dossier list makes; keeps the SQL straightforward.
    items: list[dict[str, Any]] = []
    for search, inquiry, agent_name, dossier_id in rows:
        criteria_values = list(
            db.execute(select(SearchCriterion.criterion_value).where(SearchCriterion.search_id == search.id)).scalars()
        )
        items.append(
            {
                "id": search.id,
                "inquiry_number": inquiry.code if inquiry else "",
                "search_terms": criteria_values,
                "status": search.status,
                "created_at": search.created_at,
                "created_by_agent_name": agent_name or "",
                "dossier_id": dossier_id,
            }
        )

    return items, total
