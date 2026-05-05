"""Unit tests for ProxyPool — issue #24."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from workers.shared.proxy_pool import (
    PARK_AFTER_FAILURES,
    ProxyLease,
    ProxyPool,
    _normalise_proxy_entry,
    load_user_agents,
)


def _redis_stub() -> MagicMock:
    """Minimal in-memory stand-in for the Redis API the pool uses."""
    redis = MagicMock()
    state = {"parked": set(), "fail": {}}

    def smembers(_key):
        return state["parked"]

    def sadd(_key, member):
        state["parked"].add(member)

    def srem(_key, member):
        state["parked"].discard(member)

    def incr(key):
        if "fail" in key:
            proxy_id = key.split(":")[-1]
            state["fail"][proxy_id] = state["fail"].get(proxy_id, 0) + 1
            return state["fail"][proxy_id]
        return 1

    def setter(key, value):
        if "fail" in key:
            proxy_id = key.split(":")[-1]
            state["fail"][proxy_id] = int(value)

    redis.smembers.side_effect = smembers
    redis.sadd.side_effect = sadd
    redis.srem.side_effect = srem
    redis.incr.side_effect = incr
    redis.set.side_effect = setter
    redis._state = state  # for assertions
    return redis


@pytest.mark.unit
class TestPoolConstruction:
    def test_normalise_synthesises_id_from_url(self):
        entry = _normalise_proxy_entry({"url": "http://proxy.example:8080"})
        assert entry["url"] == "http://proxy.example:8080"
        assert entry["id"]
        # Determinism: same URL → same id.
        assert _normalise_proxy_entry({"url": "http://proxy.example:8080"})["id"] == entry["id"]

    def test_normalise_preserves_explicit_id(self):
        entry = _normalise_proxy_entry({"id": "primary", "url": "http://x"})
        assert entry["id"] == "primary"

    def test_normalise_rejects_missing_url(self):
        with pytest.raises(ValueError, match="missing url"):
            _normalise_proxy_entry({"id": "p1"})


@pytest.mark.unit
class TestLease:
    def test_round_robin_across_proxies(self):
        pool = ProxyPool(
            proxies=[{"id": "a", "url": "http://a"}, {"id": "b", "url": "http://b"}],
            redis_client=_redis_stub(),
            ua_pool=["UA"],
        )
        ids = {pool.lease().proxy_id for _ in range(8)}
        assert ids == {"a", "b"}

    def test_user_agent_picked_from_pool(self):
        pool = ProxyPool(
            proxies=[{"id": "a", "url": "http://a"}],
            redis_client=_redis_stub(),
            ua_pool=["UA-1", "UA-2", "UA-3"],
        )
        seen = {pool.lease().user_agent for _ in range(50)}
        # Stochastic — but with 50 draws over 3 UAs the probability of a
        # single-value pick is negligible.
        assert seen.issubset({"UA-1", "UA-2", "UA-3"})
        assert len(seen) >= 2

    def test_skips_parked_proxies(self):
        redis = _redis_stub()
        redis._state["parked"].add("a")
        pool = ProxyPool(
            proxies=[{"id": "a", "url": "http://a"}, {"id": "b", "url": "http://b"}],
            redis_client=redis,
            ua_pool=["UA"],
        )
        for _ in range(10):
            lease = pool.lease()
            assert lease.proxy_id == "b"

    def test_empty_pool_returns_direct_lease(self):
        pool = ProxyPool(proxies=[], redis_client=_redis_stub(), ua_pool=["UA"])
        lease = pool.lease()
        assert lease.is_direct is True
        assert lease.proxy_url is None

    def test_all_parked_returns_direct_lease(self):
        redis = _redis_stub()
        redis._state["parked"].update({"a", "b"})
        pool = ProxyPool(
            proxies=[{"id": "a", "url": "http://a"}, {"id": "b", "url": "http://b"}],
            redis_client=redis,
            ua_pool=["UA"],
        )
        lease = pool.lease()
        assert lease.is_direct is True


@pytest.mark.unit
class TestReporting:
    def test_report_failure_increments_counter(self):
        redis = _redis_stub()
        pool = ProxyPool(
            proxies=[{"id": "x", "url": "http://x"}],
            redis_client=redis,
            ua_pool=["UA"],
        )
        lease = ProxyLease(proxy_id="x", proxy_url="http://x", user_agent="UA")
        pool.report_failure(lease, reason="timeout")
        assert redis._state["fail"]["x"] == 1
        pool.report_failure(lease, reason="timeout")
        assert redis._state["fail"]["x"] == 2

    def test_report_failure_parks_after_threshold(self):
        redis = _redis_stub()
        pool = ProxyPool(
            proxies=[{"id": "x", "url": "http://x"}],
            redis_client=redis,
            ua_pool=["UA"],
        )
        lease = ProxyLease(proxy_id="x", proxy_url="http://x", user_agent="UA")
        for _ in range(PARK_AFTER_FAILURES):
            pool.report_failure(lease, reason="boom")
        assert "x" in redis._state["parked"]

    def test_report_success_resets_failure_counter(self):
        redis = _redis_stub()
        pool = ProxyPool(
            proxies=[{"id": "x", "url": "http://x"}],
            redis_client=redis,
            ua_pool=["UA"],
        )
        lease = ProxyLease(proxy_id="x", proxy_url="http://x", user_agent="UA")
        pool.report_failure(lease)
        pool.report_failure(lease)
        pool.report_success(lease)
        assert redis._state["fail"]["x"] == 0

    def test_direct_lease_reports_are_no_op(self):
        redis = _redis_stub()
        pool = ProxyPool(proxies=[], redis_client=redis, ua_pool=["UA"])
        direct = ProxyLease(proxy_id=None, proxy_url=None, user_agent="UA")
        # Must not raise nor touch redis.
        pool.report_success(direct)
        pool.report_failure(direct)
        redis.incr.assert_not_called()

    def test_unpark_removes_from_set(self):
        redis = _redis_stub()
        redis._state["parked"].add("x")
        pool = ProxyPool(
            proxies=[{"id": "x", "url": "http://x"}],
            redis_client=redis,
            ua_pool=["UA"],
        )
        pool.unpark("x")
        assert "x" not in redis._state["parked"]


@pytest.mark.unit
def test_get_proxy_url_lookup():
    pool = ProxyPool(
        proxies=[{"id": "a", "url": "http://a"}, {"id": "b", "url": "http://b"}],
        redis_client=_redis_stub(),
        ua_pool=["UA"],
    )
    assert pool.get_proxy_url("a") == "http://a"
    assert pool.get_proxy_url("missing") is None


@pytest.mark.unit
def test_load_user_agents_returns_50_plus_entries():
    """Issue #24 acceptance: 50+ real browser fingerprints."""
    agents = load_user_agents()
    assert len(agents) >= 50
    # Sanity: the UA strings should look real, not placeholders.
    assert all("Mozilla/5.0" in ua for ua in agents)
