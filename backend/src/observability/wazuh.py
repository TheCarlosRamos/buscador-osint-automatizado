"""Wazuh SIEM emitter — issue #83.

The lockout transition in :func:`src.auth.service.login` calls
:meth:`WazuhEmitter.emit_account_lockout` after ``db.commit()``. The emitter
always writes a structured ``account_locked`` event via ``structlog`` (the
Wazuh agent on the FastAPI container picks this up from the application log
file and the manager evaluates rule 100005 — see
``documentation/siem/custom-rules.md``). When ``SIEM_TRANSPORT=webhook``, the
emitter additionally POSTs the same JSON payload to ``SIEM_WEBHOOK_URL`` as a
second, out-of-band path for environments where the agent is not running.

Failures of either transport must NOT propagate: the audit row in
``audit_logs`` (written before this is called) is the durable record, and the
auth flow must keep working when Wazuh is down.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import urlparse

import structlog

from src.core.config import SIEMSettings

logger = structlog.get_logger(__name__)

_LOCKOUT_EVENT = "account_locked"
_QUEUE_GROWTH_EVENT = "queue_depth_growth"
_TSA_CERT_EXPIRING_EVENT = "tsa_cert_expiring"
_SCRAPER_BROKEN_EVENT = "scraper_broken"
_ALLOWED_WEBHOOK_SCHEMES = frozenset({"http", "https"})


class WazuhEmitter:
    """Emit security events to the SIEM pipeline.

    Modeled on :class:`src.core.vault.VaultClient` (lazy init, structlog,
    fallback when disabled). Construct once per process; safe to share.
    """

    def __init__(self, settings: SIEMSettings | None = None) -> None:
        self._settings = settings or SIEMSettings()

    @property
    def settings(self) -> SIEMSettings:
        return self._settings

    def emit_account_lockout(
        self,
        *,
        user_id: int,
        email: str,
        ip: str | None,
        user_agent: str | None,
        failed_count: int,
        locked_until: datetime | None,
    ) -> None:
        """Emit a lockout-transition event. Never raises."""
        fields: dict[str, Any] = {
            "user_id": user_id,
            "email": email,
            "source_ip": ip,
            "user_agent": user_agent,
            "failed_login_count": failed_count,
            "locked_until": locked_until.isoformat() if locked_until is not None else None,
        }

        # Structlog event — primary path, always emitted. The Wazuh agent
        # tails the application log file and forwards this to the manager
        # where rule 100005 evaluates it. structlog's positional name becomes
        # the JSON ``event`` key automatically.
        logger.warning(_LOCKOUT_EVENT, **fields)

        if self._settings.transport == "webhook":
            self._post_webhook({"event": _LOCKOUT_EVENT, **fields})

    def emit_queue_depth_growth(
        self,
        *,
        queue_name: str,
        depth: int,
        ticks_above_threshold: int,
        growth_rate: float,
    ) -> None:
        """Emit a sustained-queue-growth alert (#148). Never raises.

        Sustained growth on a Celery queue indicates worker saturation —
        scraper-target outage, worker crash loop, or a flood of scrape
        requests. Wazuh rule 100006 (level 10) catches this event.
        """
        fields: dict[str, Any] = {
            "queue_name": queue_name,
            "depth": depth,
            "ticks_above_threshold": ticks_above_threshold,
            "growth_rate": growth_rate,
        }
        logger.warning(_QUEUE_GROWTH_EVENT, **fields)
        if self._settings.transport == "webhook":
            self._post_webhook({"event": _QUEUE_GROWTH_EVENT, **fields})

    def emit_scraper_broken(
        self,
        *,
        source_name: str,
        last_failure_reason: str | None,
        success_rate: float | None,
    ) -> None:
        """Emit a scraper-BROKEN-state alert (#23). Never raises.

        Fires when ``update_telemetria_fonte`` transitions a Source's
        ``health_status`` from non-BROKEN to BROKEN — i.e. the running
        success rate fell below the threshold after enough samples. An
        operator should investigate (proxy pool exhausted? target site
        layout changed? scraper bug?) and take action — possibly disable
        the source via the admin UI until fixed.
        """
        fields: dict[str, Any] = {
            "source": source_name,
            "last_failure_reason": last_failure_reason,
            "success_rate": success_rate,
        }
        logger.warning(_SCRAPER_BROKEN_EVENT, **fields)
        if self._settings.transport == "webhook":
            self._post_webhook({"event": _SCRAPER_BROKEN_EVENT, **fields})

    def emit_tsa_cert_expiring(
        self,
        *,
        affected_count: int,
        earliest_not_after: datetime,
        cert_serial: str | None,
    ) -> None:
        """Emit a TSA-cert-near-expiry alert (#68). Never raises.

        Fires once per beat run when at least one Evidence row has a
        ``tsa_cert_not_after`` inside the configured warning window
        (default 6 months). Operators are expected to schedule a
        :func:`src.queue.restamp_tasks.restamp_evidence_batch` run for
        the affected ids before the cert expires; once expired, the
        evidences lose juridical validity (CPP art. 158-B).
        """
        fields: dict[str, Any] = {
            "affected_count": affected_count,
            "earliest_not_after": earliest_not_after.isoformat(),
            "cert_serial": cert_serial,
        }
        logger.warning(_TSA_CERT_EXPIRING_EVENT, **fields)
        if self._settings.transport == "webhook":
            self._post_webhook({"event": _TSA_CERT_EXPIRING_EVENT, **fields})

    def _post_webhook(self, payload: dict[str, Any]) -> None:
        url = self._settings.webhook_url
        if not url:
            logger.warning(
                "siem_webhook_url_missing",
                msg="SIEM_TRANSPORT=webhook but SIEM_WEBHOOK_URL is empty; skipping POST",
            )
            return

        # Reject non-HTTP(S) schemes up front: ``urllib`` will happily handle
        # ``file://``, ``ftp://``, etc., which is not what the operator means
        # by "Wazuh webhook" and what bandit B310 warns about.
        scheme = urlparse(url).scheme.lower()
        if scheme not in _ALLOWED_WEBHOOK_SCHEMES:
            logger.warning("siem_webhook_invalid_scheme", scheme=scheme, url=url)
            return

        body = json.dumps(payload).encode("utf-8")
        # nosec B310 / noqa S310: scheme is whitelisted to http(s) above; URL
        # itself is operator-controlled via SIEM_WEBHOOK_URL env var.
        req = urllib_request.Request(  # noqa: S310
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib_request.urlopen(  # noqa: S310 # nosec B310
                req,
                timeout=self._settings.webhook_timeout_seconds,
            ) as response:
                status_code = getattr(response, "status", None)
                if status_code is not None and status_code >= 400:
                    logger.warning("siem_webhook_non_2xx", status=status_code, url=url)
        except (urllib_error.URLError, TimeoutError, OSError) as exc:
            # Wazuh down or unreachable — do NOT break the auth flow.
            logger.warning("siem_webhook_failed", error=str(exc), url=url)
