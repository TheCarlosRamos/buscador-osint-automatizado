"""Compat shim — moved to ``shared.vault.client`` (issues #23, #24).

Existing imports ``from src.core.vault import VaultClient`` continue to
resolve via this re-export. New code should import from
``shared.vault.client`` directly.
"""

from shared.vault.client import VaultClient

__all__ = ["VaultClient"]
