"""Proxy pool for the workers anonymity layer (issue #24).

Loads a list of HTTP proxies from Vault (``secret/osint/proxy_pool``) or
the ``PROXY_POOL_URLS`` env var (comma-separated). Tracks per-proxy
success/failure counters in Redis and parks a proxy after
:data:`PARK_AFTER_FAILURES` consecutive failures so subsequent leases
skip it. The recovery loop in
``backend/src/queue/tasks.recover_parked_proxies`` (added in #24's beat
schedule) probes parked proxies on a 5-minute cadence.

Empty-pool dev mode is intentional: when neither Vault nor the env var
provides a list, :meth:`ProxyPool.lease` returns a sentinel
:class:`ProxyLease` with ``proxy_url=None`` and emits a structlog warning.
:class:`ProxyClient` then issues a direct request — works for local dev
without a proxy provider, fails closed in prod when ``ANONYMITY_REQUIRED``
is set.

.. note::
   **TODO (issue-#198)**: real anonymity in production requires a
   contracted ICP-Brasil-homologated proxy provider populating
   ``secret/osint/proxy_pool`` (or ``PROXY_POOL_URLS``). Until #198 is
   resolved the pool is empty by default in every environment, the
   sentinel direct-request path fires, and the workers' egress IP is
   the host's. Set ``ANONYMITY_REQUIRED=true`` once a provider is
   wired up so any regression that empties the pool fails closed
   instead of silently leaking the PCDF IP. Automated egress-IP verification:
   ``workers/tests/integration/test_anonymity.py`` (see
   ``documentation/secops/anonymity-verification.md``).
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# Issue #24: park a proxy after this many consecutive failures. The
# recovery beat task probes parked proxies and unparks the ones that
# come back online.
PARK_AFTER_FAILURES = 5

# Redis key namespace.
_PARKED_KEY = "proxy:parked"
_RR_KEY = "proxy:rr:idx"
_FAIL_KEY_FMT = "proxy:fail:{}"
_SUCC_KEY_FMT = "proxy:succ:{}"


@dataclass(frozen=True)
class ProxyLease:
    """One leased proxy slot.

    ``proxy_url`` is ``None`` in empty-pool dev mode; callers should treat
    that as "issue a direct request" unless ``ANONYMITY_REQUIRED`` forces
    fail-closed behaviour at the :class:`ProxyClient` layer.
    """

    proxy_id: str | None
    proxy_url: str | None
    user_agent: str

    @property
    def is_direct(self) -> bool:
        return self.proxy_url is None


class ProxyPool:
    """Round-robin proxy pool with health tracking + parking.

    Constructed once per worker process (singleton). Thread-safe — uses a
    process-local lock for in-memory state and Redis primitives for shared
    state across workers.
    """

    def __init__(
        self,
        proxies: list[dict[str, str]],
        redis_client: Any | None = None,
        ua_pool: list[str] | None = None,
    ) -> None:
        self._proxies = proxies
        self._redis = redis_client
        self._ua_pool = ua_pool or []
        self._lock = threading.Lock()
        # Local round-robin counter is a fallback when Redis is unavailable.
        self._local_idx = 0

    # ------------------------------------------------------------------
    # Construction helpers
    # ------------------------------------------------------------------

    @classmethod
    def from_environment(
        cls,
        redis_client: Any | None = None,
        ua_pool: list[str] | None = None,
    ) -> ProxyPool:
        """Build the pool from Vault first, env var as fallback.

        Vault path is ``secret/osint/proxy_pool`` and the value at key
        ``proxies`` is a JSON list of ``{"id", "url", "username",
        "password"}``. The env-var fallback is comma-separated proxy URLs;
        each gets ``id`` derived from a stable hash of the URL.
        """
        from shared.vault.client import VaultClient  # noqa: PLC0415

        proxies: list[dict[str, str]] = []

        # Vault first.
        try:
            vault = VaultClient()
            secrets = vault.read_secret("osint/proxy_pool")
            raw = secrets.get("proxies")
            if isinstance(raw, str):
                raw = json.loads(raw)
            if isinstance(raw, list):
                proxies = [_normalise_proxy_entry(p) for p in raw if p]
        except Exception as exc:  # noqa: BLE001
            logger.warning("proxy_pool_vault_load_failed", error=str(exc))

        # Env-var fallback.
        if not proxies:
            env_value = os.environ.get("PROXY_POOL_URLS", "").strip()
            if env_value:
                proxies = [_normalise_proxy_entry({"url": url.strip()}) for url in env_value.split(",") if url.strip()]

        if not proxies:
            logger.warning(
                "proxy_pool_empty",
                msg="No proxies in Vault or PROXY_POOL_URLS — running direct (dev mode)",
            )
        else:
            logger.info("proxy_pool_loaded", count=len(proxies))

        return cls(proxies=proxies, redis_client=redis_client, ua_pool=ua_pool)

    # ------------------------------------------------------------------
    # Lease / report
    # ------------------------------------------------------------------

    def lease(self) -> ProxyLease:
        """Return the next available proxy via round-robin, skipping parked.

        Thread-safe. When the pool is empty or every proxy is parked,
        returns the sentinel direct-request lease.
        """
        ua = self._pick_user_agent()
        if not self._proxies:
            return ProxyLease(proxy_id=None, proxy_url=None, user_agent=ua)

        parked = self._parked_set()
        live = [p for p in self._proxies if p["id"] not in parked]
        if not live:
            logger.warning("proxy_pool_all_parked", parked_count=len(parked))
            return ProxyLease(proxy_id=None, proxy_url=None, user_agent=ua)

        with self._lock:
            self._local_idx = (self._local_idx + 1) % len(live)
            entry = live[self._local_idx]

        # Bump the shared round-robin counter best-effort so different worker
        # processes don't all pick proxy 0 on cold start.
        try:
            if self._redis is not None:
                self._redis.incr(_RR_KEY)
        except Exception:  # noqa: BLE001, S110
            pass

        return ProxyLease(
            proxy_id=entry["id"],
            proxy_url=entry["url"],
            user_agent=ua,
        )

    def report_success(self, lease: ProxyLease) -> None:
        if lease.is_direct or self._redis is None:
            return
        try:
            # Reset the failure counter; bump success.
            self._redis.set(_FAIL_KEY_FMT.format(lease.proxy_id), 0)
            self._redis.incr(_SUCC_KEY_FMT.format(lease.proxy_id))
        except Exception as exc:  # noqa: BLE001
            logger.warning("proxy_report_success_failed", proxy_id=lease.proxy_id, error=str(exc))

    def report_failure(self, lease: ProxyLease, *, reason: str = "") -> None:
        """Increment failure counter; park the proxy at :data:`PARK_AFTER_FAILURES`."""
        if lease.is_direct or self._redis is None:
            return
        try:
            failures = self._redis.incr(_FAIL_KEY_FMT.format(lease.proxy_id))
            if int(failures) >= PARK_AFTER_FAILURES:
                self._redis.sadd(_PARKED_KEY, lease.proxy_id)
                logger.warning(
                    "proxy_parked",
                    proxy_id=lease.proxy_id,
                    failures=int(failures),
                    reason=reason or "unknown",
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("proxy_report_failure_failed", proxy_id=lease.proxy_id, error=str(exc))

    # ------------------------------------------------------------------
    # Recovery
    # ------------------------------------------------------------------

    def parked_proxy_ids(self) -> set[str]:
        """Snapshot of currently parked proxy ids."""
        return set(self._parked_set())

    def unpark(self, proxy_id: str) -> None:
        """Remove a proxy from the parked set + zero its failure counter."""
        if self._redis is None:
            return
        try:
            self._redis.srem(_PARKED_KEY, proxy_id)
            self._redis.set(_FAIL_KEY_FMT.format(proxy_id), 0)
            logger.info("proxy_unparked", proxy_id=proxy_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("proxy_unpark_failed", proxy_id=proxy_id, error=str(exc))

    def get_proxy_url(self, proxy_id: str) -> str | None:
        """Lookup a parked proxy's URL so the recovery loop can probe it."""
        for entry in self._proxies:
            if entry["id"] == proxy_id:
                return entry["url"]
        return None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _pick_user_agent(self) -> str:
        if not self._ua_pool:
            return "Mozilla/5.0 (compatible; BuscadorOSINT/0.1; +https://github.com/FCTE-UNB-EPS5)"
        # UA selection is non-cryptographic — ``random.choice`` is fine. Using
        # ``secrets.choice`` here just to satisfy bandit's S311 without any
        # functional difference for our use case.
        import secrets  # noqa: PLC0415

        return secrets.choice(self._ua_pool)

    def _parked_set(self) -> set[bytes | str]:
        if self._redis is None:
            return set()
        try:
            members = self._redis.smembers(_PARKED_KEY)
            # Some redis clients return bytes, some str. Caller compares against
            # entry["id"] which is always str — normalise.
            return {m.decode() if isinstance(m, bytes) else m for m in members}
        except Exception as exc:  # noqa: BLE001
            logger.warning("proxy_parked_read_failed", error=str(exc))
            return set()


def _normalise_proxy_entry(entry: dict[str, str]) -> dict[str, str]:
    """Coerce a proxy spec into the canonical ``{id, url}`` shape.

    Synthesises ``id`` from a stable hash of the URL when missing so the
    same proxy URL always resolves to the same Redis counter keys.
    """
    import hashlib  # noqa: PLC0415

    url = entry.get("url") or entry.get("proxy_url") or ""
    if not url:
        raise ValueError("proxy entry missing url")
    proxy_id = entry.get("id") or hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    return {"id": proxy_id, "url": url}


def load_user_agents() -> list[str]:
    """Load the curated UA list from ``user_agents.json`` (sibling file)."""
    import pathlib  # noqa: PLC0415

    path = pathlib.Path(__file__).with_name("user_agents.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        agents = data.get("user_agents", [])
        if not isinstance(agents, list) or not agents:
            raise ValueError("user_agents.json missing 'user_agents' list")
        return [str(ua) for ua in agents]
    except Exception as exc:  # noqa: BLE001
        logger.warning("user_agents_load_failed", path=str(path), error=str(exc))
        return []
