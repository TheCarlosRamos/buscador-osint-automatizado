"""Application configuration via Pydantic Settings.

All secrets are loaded from environment variables — never hardcoded.
"""

from urllib.parse import quote_plus

from pydantic_settings import BaseSettings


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
