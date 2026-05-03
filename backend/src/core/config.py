"""Application configuration via Pydantic Settings.

All secrets are loaded from environment variables — never hardcoded.
"""

from typing import Literal
from urllib.parse import quote_plus

from pydantic_settings import BaseSettings


class OrchestrationSettings(BaseSettings):
    """Search-orchestrator knobs — issue #21.

    ``scraper_timeout_seconds`` is the per-search wall clock the timeout
    watchdog (#21 PR 4) enforces — searches stuck in ``running`` past
    this window get flipped to ``partial`` so the client can claim what
    data did arrive instead of waiting forever.

    ``max_concurrent_per_investigator`` is the rate-limit cap. Held in
    settings so production deploys can dial it without a redeploy.
    """

    model_config = {"env_prefix": "ORCHESTRATION_"}

    scraper_timeout_seconds: int = 300  # 5 minutes per #21 §4
    max_concurrent_per_investigator: int = 10


class EnvironmentSettings(BaseSettings):
    """Runtime environment classifier (dev / test / prod).

    Drives dev-vs-prod branches such as the ICP TSA mock switch in
    :func:`src.icp.icp_signature.timestamp_signature` (#69). Defaults to
    ``dev`` so a freshly-cloned repo runs without env-var setup; CI sets
    ``ENVIRONMENT=test``; production deploys MUST set ``ENVIRONMENT=prod``
    or the real TSA call is silently bypassed in favour of the in-memory
    mock — refuse to ship without it.
    """

    model_config = {"env_prefix": ""}

    environment: Literal["dev", "test", "prod"] = "dev"


class PostgresSettings(BaseSettings):
    """PostgreSQL connection defaults (docker-compose compatible)."""

    model_config = {"env_prefix": "POSTGRES_"}

    user: str = "osint"
    password: str = ""
    host: str = "localhost"
    port: int = 5432
    db: str = "osint_dev"


class RedisSettings(BaseSettings):
    """Redis connection settings."""

    model_config = {"env_prefix": "REDIS_"}

    host: str = "localhost"
    port: int = 6379
    db: int = 0
    password: str = ""
    max_memory: str = "512mb"

    @property
    def url(self) -> str:
        """Build the Redis connection URL."""
        if self.password:
            return f"redis://:{self.password}@{self.host}:{self.port}/{self.db}"
        return f"redis://{self.host}:{self.port}/{self.db}"


class VaultSettings(BaseSettings):
    """HashiCorp Vault connection settings.

    When enabled=False (default), secrets fall back to environment variables.
    This allows development without a Vault instance.
    """

    model_config = {"env_prefix": "VAULT_"}

    enabled: bool = False
    addr: str = "http://localhost:8200"
    token: str = ""
    mount_point: str = "secret"
    proxy_path: str = "osint/proxy"
    tsa_path: str = "osint/icp"
    timeout: int = 5


class AuthSettings(BaseSettings):
    """Authentication settings: JWT, password policy, lockout.

    The JWT secret is resolved with this precedence: Vault (path ``osint/auth``,
    key ``jwt_secret_key``) -> ``AUTH_JWT_SECRET_KEY`` env var. An empty value is
    only acceptable in development; production deploys must set one explicitly.
    """

    model_config = {"env_prefix": "AUTH_"}

    jwt_algorithm: str = "HS256"
    jwt_secret_key: str = ""
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_hours: int = 8
    failed_login_threshold: int = 5
    lockout_minutes: int = 15


class SIEMSettings(BaseSettings):
    """SIEM/Wazuh integration settings — issue #83.

    The emitter writes a structured ``account_locked`` event via ``structlog``
    on every lockout transition (the Wazuh agent picks it up from the
    application log file). When ``transport="webhook"``, the emitter also
    POSTs the same payload to ``webhook_url`` as an out-of-band path for
    environments where the agent is not running. ``transport="noop"`` (the
    default) keeps the auth flow working in dev without any Wazuh stack.
    """

    model_config = {"env_prefix": "SIEM_"}

    transport: Literal["noop", "webhook"] = "noop"
    webhook_url: str = ""
    webhook_timeout_seconds: float = 2.0

    # Sustained-queue-growth alert (#148): emit a Wazuh event when a queue's
    # depth has been at or above ``queue_depth_threshold`` for the last
    # ``queue_growth_ticks`` consecutive monitor ticks AND keeps growing.
    queue_growth_ticks: int = 3
    queue_depth_threshold: int = 1000


class CelerySettings(BaseSettings):
    """Celery application settings."""

    model_config = {"env_prefix": "CELERY_"}

    broker_url: str = "redis://localhost:6379/0"
    result_backend: str = "redis://localhost:6379/0"
    task_serializer: str = "json"
    result_serializer: str = "json"
    accept_content: list[str] = ["json"]
    task_track_started: bool = True
    worker_hijack_root_logger: bool = False
    task_default_queue: str = "default"
    beat_dburi: str | None = None
    beat_schema: str | None = None


def get_beat_database_url(settings: CelerySettings | None = None) -> str:
    """URL for sqlalchemy-celery-beat (Celery Beat schedule persistence in PostgreSQL).

    Uses ``CELERY_BEAT_DBURI`` when set; otherwise builds from ``POSTGRES_*``.
    """

    celery_settings = settings or CelerySettings()
    if celery_settings.beat_dburi:
        return celery_settings.beat_dburi
    pg = PostgresSettings()
    u = quote_plus(pg.user)
    if pg.password:
        p = quote_plus(pg.password)
        return f"postgresql+psycopg://{u}:{p}@{pg.host}:{pg.port}/{pg.db}"
    return f"postgresql+psycopg://{u}@{pg.host}:{pg.port}/{pg.db}"


class KafkaSettings(BaseSettings):
    """Kafka broker and topic settings."""

    model_config = {"env_prefix": "KAFKA_"}

    bootstrap_servers: str = "localhost:9092"
    internal_bootstrap_servers: str = "kafka:29092"
    client_id: str = "buscador-osint-backend"
    dossier_events_topic: str = "dossier.events"
    dossier_events_partitions: int = 3
    dossier_events_retention_ms: int = 604_800_000
    search_events_topic: str = "search.events"
    search_events_partitions: int = 6
    search_events_retention_ms: int = 259_200_000
    system_alerts_topic: str = "system.alerts"
    system_alerts_partitions: int = 1
    system_alerts_retention_ms: int = 2_592_000_000
    dead_letter_topic: str = "events.dead-letter"
    dead_letter_partitions: int = 3
    dead_letter_retention_ms: int = 2_592_000_000
