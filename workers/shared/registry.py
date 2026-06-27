"""Scraper plugin registry — issue #23.

A plugin registers itself by decorating its class with
:func:`scraper_plugin`. :func:`discover_plugins` walks the
``workers.scrapers`` package on worker boot, importing every module so the
side-effecting decorators populate the registry; the queue dispatcher then
calls :func:`select_for_query` to pick plugins for a given intent type.
"""

from __future__ import annotations

import importlib
import os
import pkgutil
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from workers.shared.base_scraper import BaseScraper

logger = structlog.get_logger(__name__)

_REGISTRY: dict[str, type[BaseScraper]] = {}


def _stub_scraper_enabled() -> bool:
    """``True`` when ``ENABLE_STUB_SCRAPER=1`` (or ``true``).

    The stub scraper generates synthetic deterministic evidence for CI / local
    development only. It must never run in production because it pollutes
    dossiers with fake results. Guard both ``list_active_plugins`` and
    ``select_for_query`` so it can't slip through either path.
    """
    return os.environ.get("ENABLE_STUB_SCRAPER", "").strip().lower() in ("1", "true")


def _residential_proxy_enabled() -> bool:
    """``True`` when ``RESIDENTIAL_PROXY_ENABLED`` is set to a truthy value.

    The Tor MVP from the ``proxy-tor`` compose profile gives effective
    egress-IP rotation for civic-data sites (Wikipedia, DOU, DODF,
    Jusbrasil, LinkedIn, Kwai) but Tor exit nodes are aggressively
    blocked by Google + the major social networks. Plugins that hit
    those targets declare ``requires_residential_proxy=True``; we flip
    this env var to ``true`` once the procured residential pool from
    #198 is wired up.
    """
    return os.environ.get("RESIDENTIAL_PROXY_ENABLED", "false").strip().lower() == "true"


def scraper_plugin(
    name: str,
    *,
    supports: list[str],
    requires_role: str = "INVESTIGATOR",
    needs_browser: bool = False,
    requires_residential_proxy: bool = False,
) -> object:
    """Class decorator that registers a :class:`BaseScraper` subclass.

    ``name`` is the source identifier persisted to ``sources.name``.
    ``supports`` lists intent types the plugin handles (``NAME``, ``CPF``,
    ``EMAIL``, ``PHONE``). ``requires_role`` gates dispatch (CPF-capable
    plugins should set ``"SUPERVISOR"`` so the orchestration filter drops
    them for INVESTIGATOR callers without a warrant). ``needs_browser=True``
    routes the task to the ``scrapers-headed`` Celery queue served by the
    Playwright image (#24). ``requires_residential_proxy=True`` flags
    plugins whose target site blocks Tor + datacenter ASNs — they are
    registered in the in-memory registry (so tests still see them) but
    :func:`select_for_query` and :func:`list_active_plugins` filter them
    out until ``RESIDENTIAL_PROXY_ENABLED=true`` (see #198).

    Re-registering an existing ``name`` raises :class:`ValueError` — a
    silent overwrite would mask a real plugin name collision.
    """

    def decorator(cls: type[BaseScraper]) -> type[BaseScraper]:
        if name in _REGISTRY and _REGISTRY[name] is not cls:
            raise ValueError(f"scraper plugin name already registered: {name!r}")
        cls.name = name
        cls.supports = list(supports)
        cls.requires_role = requires_role
        cls.needs_browser = needs_browser
        cls.requires_residential_proxy = requires_residential_proxy
        _REGISTRY[name] = cls
        logger.debug(
            "scraper_plugin_registered",
            name=name,
            supports=cls.supports,
            requires_role=requires_role,
            needs_browser=needs_browser,
            requires_residential_proxy=requires_residential_proxy,
        )
        return cls

    return decorator


def discover_plugins() -> dict[str, type[BaseScraper]]:
    """Import every module under ``workers.scrapers`` to populate the registry.

    Idempotent — re-running is safe, decorator no-ops on the same class
    reference. Logs the registered names so a worker boot log makes it
    obvious which plugins are available.
    """
    import workers.scrapers as scrapers_pkg  # noqa: PLC0415

    for _, module_name, _ in pkgutil.iter_modules(scrapers_pkg.__path__):
        importlib.import_module(f"workers.scrapers.{module_name}")

    logger.info("scraper_plugins_discovered", count=len(_REGISTRY), names=sorted(_REGISTRY.keys()))
    return dict(_REGISTRY)


def get_plugin(name: str) -> type[BaseScraper] | None:
    """Return the plugin registered under ``name``, or ``None``."""
    return _REGISTRY.get(name)


def select_for_query(
    intent_type: str,
    *,
    caller_role: str = "INVESTIGATOR",
) -> list[type[BaseScraper]]:
    """Return plugins that handle ``intent_type`` and are allowed for ``caller_role``.

    The role filter is the warrant gate from the LGPD review: CPF-capable
    plugins typically declare ``requires_role="SUPERVISOR"``, so an
    INVESTIGATOR caller silently never sees them. The audit trail still
    records the original search request at the orchestration layer.

    Plugins that declare ``requires_residential_proxy=True`` are
    additionally filtered out unless ``RESIDENTIAL_PROXY_ENABLED=true``
    — see :func:`_residential_proxy_enabled` and #198.
    """
    residential_ok = _residential_proxy_enabled()
    stub_ok = _stub_scraper_enabled()
    return [
        cls
        for name, cls in _REGISTRY.items()
        if cls.can_handle(intent_type)
        and cls.role_satisfied_by(caller_role)
        and (residential_ok or not cls.requires_residential_proxy)
        and (stub_ok or name != "stub")
    ]


def list_plugins() -> dict[str, type[BaseScraper]]:
    """Snapshot of the registry — primarily for tests + the boot-time hook."""
    return dict(_REGISTRY)


def list_active_plugins() -> dict[str, type[BaseScraper]]:
    """Plugins that should be registered as active ``Source`` rows on boot.

    Filters out residential-required plugins (Google + the social-media
    set) when ``RESIDENTIAL_PROXY_ENABLED`` is not set — those plugins
    cannot run successfully through the Tor MVP and creating their
    ``Source`` rows would just litter the dashboard with permanently-
    BROKEN entries. They re-appear automatically the moment the env
    var flips after #198 lands.
    """
    residential_ok = _residential_proxy_enabled()
    stub_ok = _stub_scraper_enabled()
    return {
        name: cls
        for name, cls in _REGISTRY.items()
        if (residential_ok or not cls.requires_residential_proxy) and (stub_ok or name != "stub")
    }


def list_registrable_plugins() -> dict[str, type[BaseScraper]]:
    """Plugins whose ``Source``-row metadata should be synced on every boot.

    Superset of :func:`list_active_plugins`: it keeps residential-only
    plugins (Google + the social set + LinkedIn/Jusbrasil) **even when
    ``RESIDENTIAL_PROXY_ENABLED`` is off**, so their
    ``requires_residential_proxy=True`` flag still reaches the ``Source``
    row. Without this the orchestration fan-out reads a stale
    ``requires_residential_proxy=False`` row and dispatches a plugin that
    can only fail (login wall / Cloudflare / datacenter block) — and the
    #400 "Sem proxy" dashboard chip never lights up. Registration is
    update-only for existing rows (``is_active`` is never touched), so a
    de-activated source stays de-activated.

    The stub is still excluded unless ``ENABLE_STUB_SCRAPER`` so a worker
    boot never silently creates an active stub ``Source`` row.
    """
    stub_ok = _stub_scraper_enabled()
    return {name: cls for name, cls in _REGISTRY.items() if stub_ok or name != "stub"}


def _reset_for_tests() -> None:
    """Wipe the registry. Tests only — never call from production code.

    Also drops cached ``workers.scrapers.*`` modules from ``sys.modules`` so
    a follow-up :func:`discover_plugins` call re-executes each module body
    (and re-fires the ``@scraper_plugin`` side-effect). Without this,
    Python's module cache makes plugin registration order-dependent across
    tests in the same session.
    """
    import sys  # noqa: PLC0415

    _REGISTRY.clear()
    cached = [name for name in sys.modules if name.startswith("workers.scrapers")]
    for name in cached:
        del sys.modules[name]
