"""TSA certificate expiry monitor + evidence re-timestamp — issue #68.

Two Celery tasks:

- :func:`monitor_tsa_cert_expiry` — daily beat task. Counts the
  evidences whose ``tsa_cert_not_after`` lands in the next
  ``_EXPIRY_WARNING_DAYS`` and have not yet been re-stamped. When the
  count is non-zero, emits a Wazuh alert (rule 100007 / level 10) so an
  operator can schedule the re-stamp before the cert dies.
- :func:`restamp_evidence_batch` — operator-triggered. For each of the
  given evidence ids, builds a new TimeStampToken over the existing
  ``tsa_token`` bytes (RFC 3161 §5.1 timestamp-over-timestamp), parses
  the new cert metadata, and inserts a child :class:`Evidence` row
  with ``parent_evidence_id`` pointing back at the original. The
  original is never mutated.

Why a child row instead of mutating: the chain-of-custody contract
(#69 PR B) requires evidences to be append-only in the verification
chain. Two rows with parent/child linkage prove the timestamp was
refreshed *while the previous cert was still valid*; an in-place
mutation would leave no audit trail of the refresh moment.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from celery import shared_task
from sqlalchemy import select

from database.connection import SessionLocal
from database.models import Evidence
from src.audit.service import record_audit
from src.icp.icp_signature import timestamp_signature
from src.icp.tsa_cert import TsaCertParseError, extract_tsa_cert_metadata
from src.observability.wazuh import WazuhEmitter

logger = structlog.get_logger(__name__)


# Issue #68 §"Procedimento operacional" calls for a 6-month warning
# window. Six months = 183 days is conservative-rounded-up and aligns
# with the FreeTSA / ICP-Brasil renewal cadences without depending on
# calendar arithmetic.
_EXPIRY_WARNING_DAYS = 183

# Marks the new (child) Evidence row as a re-stamp so monitoring queries
# can filter it out of the "needs re-stamp" set even though its
# ``tsa_cert_not_after`` may itself fall in the warning window soon.
_VERIFICATION_RESTAMPED = "RESTAMPED"


@shared_task(name="src.queue.restamp_tasks.monitor_tsa_cert_expiry")
def monitor_tsa_cert_expiry() -> dict[str, Any]:
    """Beat task. Count near-expiry evidences and alert if any.

    "Near-expiry" = ``tsa_cert_not_after <= now() + _EXPIRY_WARNING_DAYS``
    AND the evidence has no child re-stamp row already
    (``Evidence.parent_evidence_id`` matches the row we'd otherwise
    flag). Returns a small dict for the Celery result backend so a
    follow-up task or operator script can pick the affected ids without
    re-querying.
    """
    cutoff = datetime.now(UTC) + timedelta(days=_EXPIRY_WARNING_DAYS)

    session = SessionLocal()
    try:
        already_restamped = select(Evidence.parent_evidence_id).where(
            Evidence.parent_evidence_id.is_not(None),
            Evidence.verification_status == _VERIFICATION_RESTAMPED,
        )
        rows = list(
            session.execute(
                select(Evidence.id, Evidence.tsa_cert_not_after, Evidence.tsa_cert_serial)
                .where(
                    Evidence.tsa_cert_not_after.is_not(None),
                    Evidence.tsa_cert_not_after <= cutoff,
                    Evidence.id.not_in(already_restamped),
                )
                .order_by(Evidence.tsa_cert_not_after.asc())
            ).all()
        )

        affected_count = len(rows)
        if affected_count == 0:
            logger.info("tsa_cert_expiry_check_clean", cutoff=cutoff.isoformat())
            return {"affected_count": 0, "cutoff": cutoff.isoformat()}

        earliest = rows[0]
        WazuhEmitter().emit_tsa_cert_expiring(
            affected_count=affected_count,
            earliest_not_after=earliest.tsa_cert_not_after,
            cert_serial=earliest.tsa_cert_serial,
        )
        affected_ids = [row.id for row in rows]
        logger.warning(
            "tsa_cert_expiry_warning",
            affected_count=affected_count,
            earliest_not_after=earliest.tsa_cert_not_after.isoformat(),
            cutoff=cutoff.isoformat(),
        )
        return {
            "affected_count": affected_count,
            "earliest_not_after": earliest.tsa_cert_not_after.isoformat(),
            "affected_ids": affected_ids,
            "cutoff": cutoff.isoformat(),
        }
    finally:
        session.close()


@shared_task(name="src.queue.restamp_tasks.restamp_evidence_batch")
def restamp_evidence_batch(evidence_ids: list[int]) -> dict[str, Any]:
    """Apply RFC 3161 timestamp-over-timestamp to each given evidence.

    For each id:

    1. Load the original :class:`Evidence` row and its base64 TSR.
    2. Decode the TSR bytes and call :func:`timestamp_signature` over
       *those bytes* — that's the §5.1 chain that lets a future verifier
       prove the original timestamp was still valid at the moment of
       refresh.
    3. Parse the new cert metadata (so the next monitor cycle skips
       this evidence until the *new* cert nears expiry too).
    4. Insert a new Evidence row sharing ``sha256`` and
       ``storage_path`` with the original (the bytes haven't changed),
       carrying the new ``tsa_token`` + cert columns, with
       ``parent_evidence_id`` pointing at the original and
       ``verification_status = 'RESTAMPED'``.
    5. Audit ``evidence.restamp`` so chain-of-custody investigators can
       reconstruct the refresh sequence.

    Returns a dict summarising successes / failures so the operator
    invoking the batch can re-run on the failed subset.
    """
    successes: list[dict[str, int]] = []
    failures: list[dict[str, Any]] = []

    session = SessionLocal()
    try:
        for ev_id in evidence_ids:
            try:
                child_id = _restamp_one(session, ev_id)
                successes.append({"original_id": ev_id, "child_id": child_id})
            except _RestampError as exc:
                failures.append({"original_id": ev_id, "error": str(exc)})
                logger.warning("restamp_evidence_failed", evidence_id=ev_id, error=str(exc))
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    logger.info(
        "restamp_evidence_batch_finished",
        successes=len(successes),
        failures=len(failures),
    )
    return {"successes": successes, "failures": failures}


class _RestampError(Exception):
    """Internal — a single re-stamp failure that we want to record without
    aborting the whole batch."""


def _restamp_one(session, evidence_id: int) -> int:
    """Re-stamp a single evidence; return the new child Evidence id.

    Raises :class:`_RestampError` for any expected failure (missing row,
    no original token, parse error). Anything else propagates as a real
    bug.
    """
    original = session.get(Evidence, evidence_id)
    if original is None:
        raise _RestampError(f"evidence.not_found:{evidence_id}")
    if not original.tsa_token:
        raise _RestampError(f"evidence.no_tsa_token:{evidence_id}")

    try:
        original_tsr_bytes = base64.b64decode(original.tsa_token, validate=True)
    except (ValueError, TypeError) as exc:
        raise _RestampError(f"evidence.malformed_tsa_token:{exc}") from exc

    new_tsr = timestamp_signature(original_tsr_bytes)
    new_token = base64.b64encode(new_tsr).decode("ascii")

    try:
        cert = extract_tsa_cert_metadata(new_tsr)
    except TsaCertParseError as exc:
        raise _RestampError(f"evidence.new_tsr_unparseable:{exc}") from exc

    child = Evidence(
        search_id=original.search_id,
        inquiry_id=original.inquiry_id,
        collected_by=original.collected_by,
        source=original.source,
        source_url=original.source_url,
        storage_path=original.storage_path,
        sha256=original.sha256,
        content_type=original.content_type,
        tsa_token=new_token,
        tsa_cert_serial=cert.serial,
        tsa_cert_issuer=cert.issuer,
        tsa_cert_not_after=cert.not_after,
        # ``tsa_url_used`` is not lifted from the original — the new
        # stamp came from whichever TSA Vault currently resolves to,
        # which may differ from the original (cert rotation).
        verification_status=_VERIFICATION_RESTAMPED,
        parent_evidence_id=original.id,
    )
    session.add(child)
    session.flush()

    record_audit(
        session,
        actor="system:restamp",
        action="evidence.restamp",
        target_table="evidences",
        target_id=child.id,
        ip=None,
        user_agent=None,
        details={
            "original_evidence_id": original.id,
            "original_cert_serial": original.tsa_cert_serial,
            "new_cert_serial": cert.serial,
            "new_cert_not_after": cert.not_after.isoformat() if cert.not_after else None,
        },
    )

    return child.id
