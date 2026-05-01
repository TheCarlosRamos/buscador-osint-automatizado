"""Tests for core configuration settings."""

import pytest

from src.core.config import (
    CelerySettings,
    KafkaSettings,
    PostgresSettings,
    RedisSettings,
    get_beat_database_url,
)


# Test fixtures
@pytest.fixture
def redis_test_password():
    """Test password for Redis settings."""
    return "s3cret"


@pytest.fixture
def redis_short_password():
    """Short test password."""
    return "pw"


@pytest.fixture
def redis_env_password():
    """Environment-based password."""
    return "env-pw"


@pytest.mark.unit
class TestRedisSettings:
    def test_default_url_no_password(self):
        settings = RedisSettings(host="localhost", port=6379, db=0, password="")
        assert settings.url == "redis://localhost:6379/0"

    def test_url_with_password(self, redis_test_password):
        settings = RedisSettings(host="redis.internal", port=6380, db=2, password=redis_test_password)
        assert settings.url == f"redis://:{redis_test_password}@redis.internal:6380/2"

    def test_default_values(self):
        settings = RedisSettings()
        assert settings.host == "localhost"
        assert settings.port == 6379
        assert settings.db == 0
        assert settings.password == ""
        assert settings.max_memory == "512mb"

    def test_custom_values(self, redis_short_password):
        settings = RedisSettings(host="10.0.0.1", port=6380, db=3, password=redis_short_password, max_memory="1gb")
        assert settings.host == "10.0.0.1"
        assert settings.port == 6380
        assert settings.db == 3
        assert settings.max_memory == "1gb"

    def test_from_env(self, monkeypatch, redis_env_password):
        monkeypatch.setenv("REDIS_HOST", "env-host")
        monkeypatch.setenv("REDIS_PORT", "7777")
        monkeypatch.setenv("REDIS_DB", "5")
        monkeypatch.setenv("REDIS_PASSWORD", redis_env_password)
        settings = RedisSettings()
        assert settings.url == f"redis://:{redis_env_password}@env-host:7777/5"


@pytest.mark.unit
class TestCelerySettings:
    def test_defaults(self):
        settings = CelerySettings()
        assert settings.task_serializer == "json"
        assert settings.result_serializer == "json"
        assert settings.accept_content == ["json"]
        assert settings.task_track_started is True
        assert settings.worker_hijack_root_logger is False
        assert settings.task_default_queue == "default"

    def test_json_only_serialization(self):
        """Ensure pickle is never accepted (security requirement)."""
        settings = CelerySettings()
        assert "pickle" not in settings.accept_content
        assert settings.task_serializer != "pickle"
        assert settings.result_serializer != "pickle"

    def test_from_env(self, monkeypatch):
        monkeypatch.setenv("CELERY_BROKER_URL", "redis://custom:6379/1")
        monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://custom:6379/2")
        settings = CelerySettings()
        assert settings.broker_url == "redis://custom:6379/1"
        assert settings.result_backend == "redis://custom:6379/2"


@pytest.mark.unit
class TestBeatDatabaseUrl:
    def test_explicit_beat_dburi(self, monkeypatch):
        monkeypatch.setenv("CELERY_BEAT_DBURI", "postgresql+psycopg://u:p@db:5432/beatdb")
        assert get_beat_database_url() == "postgresql+psycopg://u:p@db:5432/beatdb"

    def test_derived_from_postgres_env(self, monkeypatch):
        monkeypatch.delenv("CELERY_BEAT_DBURI", raising=False)
        monkeypatch.setenv("POSTGRES_USER", "osint")
        monkeypatch.setenv("POSTGRES_PASSWORD", "secret@x")
        monkeypatch.setenv("POSTGRES_HOST", "postgres.internal")
        monkeypatch.setenv("POSTGRES_PORT", "5433")
        monkeypatch.setenv("POSTGRES_DB", "osint_dev")
        url = get_beat_database_url()
        assert url.startswith("postgresql+psycopg://")
        assert "postgres.internal:5433" in url
        assert "secret%40x" in url

    def test_postgres_defaults(self):
        pg = PostgresSettings()
        assert pg.host == "localhost"
        assert pg.port == 5432


@pytest.mark.unit
class TestKafkaSettings:
    def test_defaults(self):
        settings = KafkaSettings()
        assert settings.bootstrap_servers == "localhost:9092"
        assert settings.internal_bootstrap_servers == "kafka:29092"
        assert settings.client_id == "buscador-osint-backend"
        assert settings.dossier_events_topic == "dossier.events"
        assert settings.dossier_events_partitions == 3
        assert settings.dossier_events_retention_ms == 604_800_000
        assert settings.search_events_topic == "search.events"
        assert settings.search_events_partitions == 6
        assert settings.search_events_retention_ms == 259_200_000
        assert settings.system_alerts_topic == "system.alerts"
        assert settings.system_alerts_partitions == 1
        assert settings.system_alerts_retention_ms == 2_592_000_000
        assert settings.dead_letter_topic == "events.dead-letter"
        assert settings.dead_letter_partitions == 3
        assert settings.dead_letter_retention_ms == 2_592_000_000

    def test_from_env(self, monkeypatch):
        monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:19092")
        monkeypatch.setenv("KAFKA_INTERNAL_BOOTSTRAP_SERVERS", "broker:9092")
        monkeypatch.setenv("KAFKA_CLIENT_ID", "custom-client")
        monkeypatch.setenv("KAFKA_DOSSIER_EVENTS_TOPIC", "custom.dossier")
        monkeypatch.setenv("KAFKA_DOSSIER_EVENTS_PARTITIONS", "4")
        monkeypatch.setenv("KAFKA_DOSSIER_EVENTS_RETENTION_MS", "1000")
        monkeypatch.setenv("KAFKA_SEARCH_EVENTS_TOPIC", "custom.search")
        monkeypatch.setenv("KAFKA_SEARCH_EVENTS_PARTITIONS", "8")
        monkeypatch.setenv("KAFKA_SEARCH_EVENTS_RETENTION_MS", "2000")
        monkeypatch.setenv("KAFKA_SYSTEM_ALERTS_TOPIC", "custom.alerts")
        monkeypatch.setenv("KAFKA_SYSTEM_ALERTS_PARTITIONS", "2")
        monkeypatch.setenv("KAFKA_SYSTEM_ALERTS_RETENTION_MS", "3000")
        monkeypatch.setenv("KAFKA_DEAD_LETTER_TOPIC", "custom.dead-letter")
        monkeypatch.setenv("KAFKA_DEAD_LETTER_PARTITIONS", "5")
        monkeypatch.setenv("KAFKA_DEAD_LETTER_RETENTION_MS", "4000")

        settings = KafkaSettings()

        assert settings.bootstrap_servers == "localhost:19092"
        assert settings.internal_bootstrap_servers == "broker:9092"
        assert settings.client_id == "custom-client"
        assert settings.dossier_events_topic == "custom.dossier"
        assert settings.dossier_events_partitions == 4
        assert settings.dossier_events_retention_ms == 1000
        assert settings.search_events_topic == "custom.search"
        assert settings.search_events_partitions == 8
        assert settings.search_events_retention_ms == 2000
        assert settings.system_alerts_topic == "custom.alerts"
        assert settings.system_alerts_partitions == 2
        assert settings.system_alerts_retention_ms == 3000
        assert settings.dead_letter_topic == "custom.dead-letter"
        assert settings.dead_letter_partitions == 5
        assert settings.dead_letter_retention_ms == 4000
