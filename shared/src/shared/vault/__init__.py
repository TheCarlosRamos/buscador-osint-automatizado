"""HashiCorp Vault client + settings."""

from shared.vault.client import VaultClient
from shared.vault.settings import VaultSettings

__all__ = ["VaultClient", "VaultSettings"]
