"""Concurrent-search rate limiter — issue #21 acceptance.

Investigators are capped at 10 concurrent searches; supervisors and
administrators bypass the cap entirely (they orchestrate sweeps that
need to fan out wider).

State lives in Redis under ``orchestration:in_flight:user:{user_id}``
because (a) the orchestrator is stateless across requests and (b)
multiple API replicas behind the load balancer must agree on the
counter without a Postgres round-trip per call. We use ``INCR`` /
``DECR`` for atomic counter updates and a TTL of 30 minutes as a
safety net so a crashed orchestrator can't permanently consume a
slot.

Rate-limit acquisition raises :class:`RateLimitExceeded` so the
router maps it to HTTP 429 cleanly. Tests inject a ``redis.Redis``
double via the constructor.
"""

from __future__ import annotations

from typing import Protocol

import structlog

logger = structlog.get_logger(__name__)


# Default cap from issue #21. Configurable via OrchestrationSettings
# in PR 4; until then this is the hard-coded value.
DEFAULT_MAX_CONCURRENT_INVESTIGATOR = 10

# 30-minute TTL on the counter. Long enough that a typical search +
# orchestration finishes well within the window; short enough that a
# crashed orchestrator releases its slot before the user notices.
_COUNTER_TTL_SECONDS = 30 * 60


# Roles that bypass the rate limit entirely. SUPERVISOR /
# ADMINISTRATOR may need to orchestrate large sweeps; the cap is a
# guardrail for individual investigators, not a denial-of-service
# defence.
_UNCAPPED_ROLES: frozenset[str] = frozenset({"SUPERVISOR", "ADMINISTRATOR"})


class RateLimitExceeded(Exception):  # noqa: N818
    """Raised by :meth:`ConcurrencyRateLimiter.acquire` when the user's
    concurrent-search count would exceed the configured cap.

    Name matches the slowapi / fastapi-limiter idiom so call-site code
    reads naturally; the ``Error`` suffix ruff rule N818 doesn't apply
    to canonical "exceeded" exception names.
    """

    def __init__(self, *, user_id: int | str, current: int, cap: int) -> None:
        super().__init__(f"user {user_id} has {current} concurrent searches in flight; cap is {cap}")
        self.user_id = user_id
        self.current = current
        self.cap = cap


class _RedisProtocol(Protocol):
    """Subset of the redis-py API used by this module."""

    def incr(self, name: str) -> int: ...
    def decr(self, name: str) -> int: ...
    def expire(self, name: str, time: int) -> bool: ...
    def get(self, name: str) -> bytes | str | None: ...
    def delete(self, *names: str) -> int: ...


class ConcurrencyRateLimiter:
    """Redis-backed concurrent-search counter."""

    def __init__(
        self,
        client: _RedisProtocol,
        *,
        max_concurrent: int = DEFAULT_MAX_CONCURRENT_INVESTIGATOR,
        ttl_seconds: int = _COUNTER_TTL_SECONDS,
    ) -> None:
        self._client = client
        self._max_concurrent = max_concurrent
        self._ttl_seconds = ttl_seconds

    def acquire(self, user_id: int | str, role: str) -> int:
        """Reserve a slot for ``user_id``. Returns the new in-flight count.

        Bypasses the cap for SUPERVISOR / ADMINISTRATOR roles. Raises
        :class:`RateLimitExceeded` for INVESTIGATOR (and any other role
        not in :data:`_UNCAPPED_ROLES`) when the new count would exceed
        :attr:`_max_concurrent`. The increment is rolled back on
        rejection so a refused request doesn't permanently consume a
        slot.
        """
        normalised = role.upper() if isinstance(role, str) else str(role).upper()
        if normalised in _UNCAPPED_ROLES:
            return 0  # uncapped — never read or write the counter

        key = self._key(user_id)
        new_count = self._client.incr(key)
        # First-time INCR creates the key with no TTL; set one so a
        # crashed orchestrator can't permanently consume a slot.
        if new_count == 1:
            self._client.expire(key, self._ttl_seconds)

        if new_count > self._max_concurrent:
            # Refuse the slot. Roll back the increment so the user can
            # retry once their other searches finish.
            try:
                self._client.decr(key)
            except Exception as exc:  # noqa: BLE001
                # Log but don't shadow the rate-limit error — the TTL
                # guarantees the counter will eventually catch up even
                # if the rollback fails.
                logger.warning("rate_limiter_rollback_failed", error=str(exc))
            raise RateLimitExceeded(
                user_id=user_id,
                current=new_count - 1,
                cap=self._max_concurrent,
            )

        logger.info(
            "rate_limiter_acquired",
            user_id=user_id,
            in_flight=new_count,
            cap=self._max_concurrent,
        )
        return new_count

    def release(self, user_id: int | str, role: str) -> None:
        """Decrement the counter, with a floor at 0.

        Idempotent for double-release (the floor prevents negative
        values). No-op for uncapped roles — they never incremented.
        """
        normalised = role.upper() if isinstance(role, str) else str(role).upper()
        if normalised in _UNCAPPED_ROLES:
            return
        key = self._key(user_id)
        new_count = self._client.decr(key)
        if new_count < 0:
            # Race condition or double release — clamp to 0.
            self._client.delete(key)

    def in_flight(self, user_id: int | str) -> int:
        """Return the current in-flight count for ``user_id`` (debug helper)."""
        raw = self._client.get(self._key(user_id))
        if raw is None:
            return 0
        try:
            return int(raw)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _key(user_id: int | str) -> str:
        return f"orchestration:in_flight:user:{user_id}"
