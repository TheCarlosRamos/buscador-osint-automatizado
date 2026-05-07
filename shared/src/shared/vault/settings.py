"""HashiCorp Vault connection settings.

Extracted from ``backend/src/core/config.py`` so the workers tier can
construct a ``VaultClient`` without importing backend-only modules.
``backend/src/core/config.py`` re-exports :class:`VaultSettings` from
this module so existing ``from src.core.config import VaultSettings``
imports keep resolving.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings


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
    rag_path: str = "osint/rag"
    tsa_path: str = "osint/icp"
    timeout: int = 5
