"""Unit tests for the sustained-queue-growth Beat task — issue #148."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from src.queue.tasks import _is_monotonically_growing, monitor_queue_depth_growth

pytestmark = pytest.mark.unit


@pytest.fixture
def patched_redis(fake_redis):
    """Make ``_get_redis_client`` return the FakeRedis fixture."""
    with patch("src.queue.tasks._get_redis_client", return_value=fake_redis):
        yield fake_redis


@pytest.fixture
def patched_settings():
    """Tight thresholds so tests don't have to push 1000+ messages."""
    fake = MagicMock()
    fake.queue_growth_ticks = 3
    fake.queue_depth_threshold = 100
    with patch("src.queue.tasks.SIEMSettings", return_value=fake):
        yield fake


@pytest.fixture
def mock_emitter():
    instance = MagicMock()
    with patch("src.queue.tasks.WazuhEmitter", return_value=instance) as cls:
        yield cls, instance


def _seed_depths(redis_client, queue: str, *, depths: list[int]) -> None:
    """Pre-seed the sliding-window history.

    ``depths`` is in chronological order (newest first), matching what the
    task stores: history[0] is the most recent reading. We LPUSH in reverse
    so the newest ends up at index 0.
    """
    for d in reversed(depths):
        redis_client.lpush(f"queue_depth_history:{queue}", d)


class TestMonotonicallyGrowingHelper:
    def test_strictly_growing(self):
        assert _is_monotonically_growing([300, 200, 100]) is True  # newest first

    def test_flat_is_growing(self):
        assert _is_monotonically_growing([200, 200, 200]) is True

    def test_decreasing(self):
        assert _is_monotonically_growing([100, 200, 300]) is False

    def test_oscillating(self):
        assert _is_monotonically_growing([200, 100, 300]) is False

    def test_singleton(self):
        assert _is_monotonically_growing([42]) is True


class TestMonitorQueueDepthGrowth:
    def _set_llen(self, fake_redis, queue: str, n: int) -> None:
        """Make ``check_queue_depths`` see depth=n on ``queue``."""
        for _ in range(n):
            fake_redis.lpush(queue, "x")

    def test_alert_fires_when_window_full_and_growing(self, patched_redis, patched_settings, mock_emitter):
        # Two prior readings already in history (older than current tick).
        _seed_depths(patched_redis, "scrapers", depths=[150, 110])  # newest=150, then 110
        # Current tick: depth = 200. After LPUSH window becomes [200, 150, 110].
        self._set_llen(patched_redis, "scrapers", 200)

        result = monitor_queue_depth_growth()

        _, emitter = mock_emitter
        emitter.emit_queue_depth_growth.assert_called_once()
        call = emitter.emit_queue_depth_growth.call_args
        assert call.kwargs["queue_name"] == "scrapers"
        assert call.kwargs["depth"] == 200
        assert call.kwargs["ticks_above_threshold"] == 3
        # growth_rate = (200 - 110) / 3 = 30.0
        assert call.kwargs["growth_rate"] == pytest.approx(30.0)
        assert "scrapers" in result["alerts_fired"]

    def test_no_alert_when_below_threshold(self, patched_redis, patched_settings, mock_emitter):
        _seed_depths(patched_redis, "scrapers", depths=[60, 40])
        self._set_llen(patched_redis, "scrapers", 80)  # all under threshold=100

        result = monitor_queue_depth_growth()

        _, emitter = mock_emitter
        emitter.emit_queue_depth_growth.assert_not_called()
        assert result["alerts_fired"] == []

    def test_no_alert_when_above_threshold_but_decreasing(self, patched_redis, patched_settings, mock_emitter):
        _seed_depths(patched_redis, "scrapers", depths=[400, 600])  # newest 400, older 600
        self._set_llen(patched_redis, "scrapers", 200)  # window becomes [200, 400, 600] -> shrinking

        monitor_queue_depth_growth()
        _, emitter = mock_emitter
        emitter.emit_queue_depth_growth.assert_not_called()

    def test_no_alert_on_first_run_window_not_full(self, patched_redis, patched_settings, mock_emitter):
        # No prior history. Single tick = window of 1.
        self._set_llen(patched_redis, "scrapers", 500)

        monitor_queue_depth_growth()
        _, emitter = mock_emitter
        emitter.emit_queue_depth_growth.assert_not_called()

    def test_redis_error_on_one_queue_does_not_block_others(self, patched_redis, patched_settings, mock_emitter):
        # 'scrapers' is healthy and growing; 'evidence' would return -1 from check_queue_depths.
        _seed_depths(patched_redis, "scrapers", depths=[150, 110])
        self._set_llen(patched_redis, "scrapers", 200)

        # Force check_queue_depths to claim 'evidence' is broken (-1).
        with patch(
            "src.queue.tasks.check_queue_depths",
            return_value={"scrapers": 200, "evidence": -1, "default": 0, "dead_letter": 0},
        ):
            monitor_queue_depth_growth()

        _, emitter = mock_emitter
        # 'scrapers' alert still fires; 'evidence' is silently skipped.
        assert emitter.emit_queue_depth_growth.call_count == 1
        assert emitter.emit_queue_depth_growth.call_args.kwargs["queue_name"] == "scrapers"

    def test_emitter_failure_does_not_break_loop_for_other_queues(self, patched_redis, patched_settings, mock_emitter):
        # Two queues both eligible; the first emit raises, the second must still fire.
        for queue in ("scrapers", "evidence"):
            _seed_depths(patched_redis, queue, depths=[150, 110])
            self._set_llen(patched_redis, queue, 200)

        _, emitter = mock_emitter
        emitter.emit_queue_depth_growth.side_effect = [RuntimeError("wazuh down"), None]

        # Must not raise.
        result = monitor_queue_depth_growth()
        assert emitter.emit_queue_depth_growth.call_count == 2
        # Only the second one made it into 'alerts_fired'; the first failed.
        assert "evidence" in result["alerts_fired"]
        assert "scrapers" not in result["alerts_fired"]

    def test_history_is_capped_at_window_size(self, patched_redis, patched_settings, mock_emitter):
        # Pre-seed 5 entries; window is 3. After LPUSH+LTRIM we should have 3.
        _seed_depths(patched_redis, "scrapers", depths=[180, 170, 160, 150, 140])
        self._set_llen(patched_redis, "scrapers", 200)

        monitor_queue_depth_growth()

        history = patched_redis.lrange("queue_depth_history:scrapers", 0, -1)
        assert len(history) == 3
        assert history[0] == "200"  # newest
