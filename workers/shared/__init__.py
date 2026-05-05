"""Workers-internal shared code: BaseScraper, plugin registry, ProxyClient.

NOT to be confused with the cross-package ``shared/`` tree (BaseScraperTask,
VaultClient) installed via pip — that one is imported as ``shared.X``,
this one is imported as ``workers.shared.X``.
"""

from workers.shared.base_scraper import BaseScraper
from workers.shared.proxy_client import (
    AnonymityRequiredError,
    ProxyClient,
    ProxyExhaustedError,
    ProxyResponse,
)
from workers.shared.proxy_pool import ProxyLease, ProxyPool, load_user_agents
from workers.shared.registry import discover_plugins, scraper_plugin, select_for_query

__all__ = [
    "AnonymityRequiredError",
    "BaseScraper",
    "ProxyClient",
    "ProxyExhaustedError",
    "ProxyLease",
    "ProxyPool",
    "ProxyResponse",
    "discover_plugins",
    "load_user_agents",
    "scraper_plugin",
    "select_for_query",
]
