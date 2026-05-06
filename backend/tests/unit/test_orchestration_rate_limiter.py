"""Unit tests for :mod:`src.orchestration.rate_limiter` (issue #21)."""

from __future__ import annotations

import fakeredis
import pytest

from src.orchestration.rate_limiter import (
    ConcurrencyRateLimiter,
    RateLimitExceeded,
)


@pytest.fixture
def redis_client() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def limiter(redis_client: fakeredis.FakeRedis) -> ConcurrencyRateLimiter:
    return ConcurrencyRateLimiter(client=redis_client, max_concurrent=10)


@pytest.mark.unit
class TestAcquire:
    def test_first_acquisition_returns_one(self, limiter: ConcurrencyRateLimiter):
        assert limiter.acquire(user_id=1, role="INVESTIGATOR") == 1

    def test_subsequent_acquisitions_increment_counter(self, limiter: ConcurrencyRateLimiter):
        for expected in range(1, 6):
            assert limiter.acquire(user_id=1, role="INVESTIGATOR") == expected

    def test_eleventh_acquisition_raises_rate_limit_exceeded(self, limiter: ConcurrencyRateLimiter):
        for _ in range(10):
            limiter.acquire(user_id=1, role="INVESTIGATOR")
        with pytest.raises(RateLimitExceeded) as excinfo:
            limiter.acquire(user_id=1, role="INVESTIGATOR")
        # The exception carries the structured fields the API needs to
        # build a useful 429 response.
        assert excinfo.value.cap == 10
        assert excinfo.value.current == 10
        assert excinfo.value.user_id == 1

    def test_rejected_acquire_rolls_back_counter(self, limiter: ConcurrencyRateLimiter):
        for _ in range(10):
            limiter.acquire(user_id=1, role="INVESTIGATOR")
        with pytest.raises(RateLimitExceeded):
            limiter.acquire(user_id=1, role="INVESTIGATOR")
        # The 11th attempt was rejected; counter must be back to 10 so a
        # later release() doesn't permanently strand a slot.
        assert limiter.in_flight(user_id=1) == 10


@pytest.mark.unit
class TestUncappedRoles:
    def test_supervisor_is_not_rate_limited(self, limiter: ConcurrencyRateLimiter):
        # Cycle past the cap. SUPERVISOR is uncapped per #21.
        for _ in range(20):
            assert limiter.acquire(user_id=2, role="SUPERVISOR") == 0
        # Counter is never written for uncapped roles.
        assert limiter.in_flight(user_id=2) == 0

    def test_administrator_is_not_rate_limited(self, limiter: ConcurrencyRateLimiter):
        for _ in range(20):
            assert limiter.acquire(user_id=3, role="ADMINISTRATOR") == 0
        assert limiter.in_flight(user_id=3) == 0

    def test_role_matching_is_case_insensitive(self, limiter: ConcurrencyRateLimiter):
        # Pin defensive handling — the SAEnum enforces upper-case at the
        # boundary, but a future direct caller might pass lower-case.
        for _ in range(20):
            limiter.acquire(user_id=4, role="supervisor")
        assert limiter.in_flight(user_id=4) == 0


@pytest.mark.unit
class TestRelease:
    def test_release_decrements_counter(self, limiter: ConcurrencyRateLimiter):
        limiter.acquire(user_id=1, role="INVESTIGATOR")
        limiter.acquire(user_id=1, role="INVESTIGATOR")
        limiter.release(user_id=1, role="INVESTIGATOR")
        assert limiter.in_flight(user_id=1) == 1

    def test_release_with_floor_at_zero(self, limiter: ConcurrencyRateLimiter):
        # Idempotent: double-release doesn't push the counter below 0.
        limiter.release(user_id=1, role="INVESTIGATOR")
        limiter.release(user_id=1, role="INVESTIGATOR")
        assert limiter.in_flight(user_id=1) == 0

    def test_release_for_uncapped_role_is_noop(
        self, limiter: ConcurrencyRateLimiter, redis_client: fakeredis.FakeRedis
    ):
        # Pin that uncapped roles never touch the counter — release()
        # for them must not flip a nonexistent key into existence.
        limiter.release(user_id=99, role="SUPERVISOR")
        assert redis_client.get("orchestration:in_flight:user:99") is None


@pytest.mark.unit
class TestPerUserIsolation:
    def test_different_users_have_independent_counters(self, limiter: ConcurrencyRateLimiter):
        for _ in range(10):
            limiter.acquire(user_id=1, role="INVESTIGATOR")
        # User 2 should have their full quota — they're not affected by
        # user 1's slots.
        for expected in range(1, 11):
            assert limiter.acquire(user_id=2, role="INVESTIGATOR") == expected


@pytest.mark.unit
class TestTtl:
    def test_first_acquisition_sets_ttl(self, limiter: ConcurrencyRateLimiter, redis_client: fakeredis.FakeRedis):
        # A crashed orchestrator can't permanently consume a slot —
        # the TTL is the safety net.
        limiter.acquire(user_id=1, role="INVESTIGATOR")
        ttl = redis_client.ttl("orchestration:in_flight:user:1")
        assert ttl > 0
