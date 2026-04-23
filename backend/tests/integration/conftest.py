"""Integration test fixtures — requires a running Redis instance."""

import os

import pytest
import redis

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")


@pytest.fixture
def redis_client() -> redis.Redis:
    """Real Redis connection for integration tests, or fakeredis in CI.

    Flushes the test database on teardown.
    """
    if os.getenv("CI", "false").lower() == "true":
        from unittest.mock import MagicMock

        import fakeredis

        client = fakeredis.FakeRedis(decode_responses=True)
        # Mock INFO command
        client.info = MagicMock(
            return_value={
                "used_memory_human": "1MB",
                "used_memory_peak_human": "2MB",
                "uptime_in_seconds": 100,
                "aof_enabled": 1,
                "aof_rewrite_in_progress": 0,
            }
        )
        # Mock CONFIG GET command
        client.config_get = MagicMock(
            return_value={
                "appendonly": "yes",
                "appendfsync": "everysec",
                "save": "900 1 300 10 60 10000",
                "maxmemory-policy": "allkeys-lru",
            }
        )
        client.bgrewriteaof = MagicMock(return_value=True)
        yield client
        return

    client = redis.from_url(REDIS_URL, decode_responses=True)
    try:
        client.ping()
    except redis.ConnectionError:
        pytest.skip("Redis not available — start with: docker compose up redis -d")
    yield client
    client.flushdb()
    client.close()
