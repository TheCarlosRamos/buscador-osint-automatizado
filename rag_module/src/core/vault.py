"""HashiCorp Vault client for secret retrieval.

Falls back to environment variables when Vault is disabled or unreachable,
ensuring development environments work without a running Vault instance.
"""

from __future__ import annotations

from typing import Any

from loguru import logger
from pydantic_settings import BaseSettings, SettingsConfigDict


class VaultSettings(BaseSettings):
    """HashiCorp Vault connection settings."""

    model_config = SettingsConfigDict(env_prefix="VAULT_", extra="ignore")

    enabled: bool = False
    addr: str = "http://localhost:8200"
    token: str = ""
    mount_point: str = "secret"
    rag_path: str = "osint/rag"
    timeout: int = 5


class VaultClient:
    """Thin wrapper around hvac for KV-v2 secret retrieval."""

    def __init__(self, settings: VaultSettings | None = None) -> None:
        self._settings = settings or VaultSettings()
        self._client: Any | None = None
        self._initialized = False

    def _ensure_client(self) -> bool:
        """Lazily initialize the hvac client. Returns True if Vault is usable."""
        if self._initialized:
            return self._client is not None

        self._initialized = True

        if not self._settings.enabled:
            logger.info("[VAULT] Vault integration disabled, using env var fallback")
            return False

        try:
            import hvac

            self._client = hvac.Client(
                url=self._settings.addr,
                token=self._settings.token,
                timeout=self._settings.timeout,
            )
            if not self._client.is_authenticated():
                logger.warning(f"[VAULT] Vault auth failed at {self._settings.addr}")
                self._client = None
                return False
            logger.info(f"[VAULT] Vault connected to {self._settings.addr}")
            return True
        except Exception as exc:
            logger.warning(f"[VAULT] Vault connection failed at {self._settings.addr}: {exc}")
            self._client = None
            return False

    def read_secret(self, path: str, mount_point: str | None = None) -> dict[str, Any]:
        """Read a KV-v2 secret. Returns empty dict on failure."""
        if not self._ensure_client():
            return {}

        mount = mount_point or self._settings.mount_point
        try:
            response = self._client.secrets.kv.v2.read_secret_version(
                path=path,
                mount_point=mount,
            )
            return response.get("data", {}).get("data", {})
        except Exception as exc:
            logger.warning(f"[VAULT] Vault read failed for {path}: {exc}")
            return {}

    def get_rag_secrets(self) -> dict[str, Any]:
        """Resolve RAG secrets from Vault or fall back to env vars."""
        secrets = self.read_secret(self._settings.rag_path)
        if secrets:
            logger.info("[VAULT] RAG secrets loaded from Vault")
            return secrets

        logger.info("[VAULT] Using environment variables for secrets")
        return {}
