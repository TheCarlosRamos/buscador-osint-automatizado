"""Abstract base for every scraper plugin.

Plugins inherit from :class:`BaseScraper` and decorate the class with
:func:`workers.shared.registry.scraper_plugin` to register their ``name``,
``supports``, ``requires_role``, and ``needs_browser`` metadata.

The contract intentionally mirrors the prototype's ``BaseScraper`` shape
in ``web_crawlers_/backend/scrapers/base.py`` (``search(intent: dict) ->
list[dict]``) so the migration of the 10 existing scrapers stays
mechanical — the only delta is replacing direct ``requests`` calls with
the injected ``http_client`` (which becomes :class:`ProxyClient` in #24).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Protocol


class HTTPClient(Protocol):
    """Minimal HTTP client interface implemented by ``ProxyClient`` in #24.

    Defined as a ``typing.Protocol`` so :class:`BaseScraper` can be tested
    against an in-memory mock without depending on the full ProxyClient
    implementation. The :class:`StubScraper` uses ``None`` and never makes
    network calls.
    """

    def get(self, url: str, **kwargs: Any) -> Any: ...
    def post(self, url: str, **kwargs: Any) -> Any: ...
    # ``render`` is only callable on the headed worker image (Playwright +
    # Chromium). Browser-fallback plugins (``needs_browser=True``) gate the
    # call behind a ``hasattr`` / try-except so unit tests can pass a stub
    # client without implementing the renderer.
    def render(self, url: str, **kwargs: Any) -> str: ...


# Roles ordered by privilege (lower index → less privilege). Used by the
# orchestration-layer filter to drop plugins whose ``requires_role`` exceeds
# the caller's role. Mirrors backend's ``UserRole`` enum order.
ROLE_HIERARCHY: tuple[str, ...] = ("INVESTIGATOR", "SUPERVISOR", "ADMINISTRATOR")


class BaseScraper(ABC):
    """Abstract base class for OSINT data-source scrapers."""

    name: ClassVar[str]
    supports: ClassVar[list[str]]
    requires_role: ClassVar[str] = "INVESTIGATOR"
    needs_browser: ClassVar[bool] = False
    # ``requires_residential_proxy=True`` means the target site blocks
    # Tor exit nodes + datacenter-ASN proxies (Google, Instagram, TikTok,
    # Facebook). Until the residential pool lands via #198 the registry
    # filters these plugins out and the boot hook skips registering their
    # ``Source`` rows. Default ``False`` keeps every existing plugin
    # working with the Tor MVP from the proxy-tor profile.
    requires_residential_proxy: ClassVar[bool] = False

    def __init__(self, http_client: HTTPClient | None = None) -> None:
        self.http_client = http_client

    @abstractmethod
    def search(self, intent: dict[str, Any]) -> list[dict[str, Any]]:
        """Run the search.

        ``intent`` is ``{"type": NAME|CPF|EMAIL|PHONE, "value": str}``.
        Returns a list of result dicts that conform to backend's
        ``src.etl.schemas.ScraperResult`` so the existing ETL chain
        consumes them unchanged.
        """

    @classmethod
    def can_handle(cls, intent_type: str) -> bool:
        """``True`` if this plugin handles ``intent_type`` queries."""
        return intent_type in cls.supports

    @classmethod
    def role_satisfied_by(cls, caller_role: str) -> bool:
        """``True`` if a caller with ``caller_role`` may invoke this plugin.

        Roles outside :data:`ROLE_HIERARCHY` are treated as below the
        lowest known role — fail-closed.
        """
        try:
            required_idx = ROLE_HIERARCHY.index(cls.requires_role)
        except ValueError:
            return False
        try:
            caller_idx = ROLE_HIERARCHY.index(caller_role)
        except ValueError:
            return False
        return caller_idx >= required_idx
