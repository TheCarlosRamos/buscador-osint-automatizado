"""Scraper plugin registry — issue #23.

A plugin registers itself by decorating its class with
:func:`scraper_plugin`. :func:`discover_plugins` walks the
``workers.scrapers`` package on worker boot, importing every module so the
side-effecting decorators populate the registry; the queue dispatcher then
calls :func:`select_for_query` to pick plugins for a given intent type.
"""

from __future__ import annotations

import importlib
import pkgutil
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from workers.shared.base_scraper import BaseScraper

logger = structlog.get_logger(__name__)

_REGISTRY: dict[str, type[BaseScraper]] = {}


def scraper_plugin(
    name: str,
    *,
    supports: list[str],
    requires_role: str = "INVESTIGATOR",
    needs_browser: bool = False,
) -> object:
    """Class decorator that registers a :class:`BaseScraper` subclass.

    ``name`` is the source identifier persisted to ``sources.name``.
    ``supports`` lists intent types the plugin handles (``NAME``, ``CPF``,
    ``EMAIL``, ``PHONE``). ``requires_role`` gates dispatch (CPF-capable
    plugins should set ``"SUPERVISOR"`` so the orchestration filter drops
    them for INVESTIGATOR callers without a warrant). ``needs_browser=True``
    routes the task to the ``scrapers-headed`` Celery queue served by the
    Playwright image (#24).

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
        _REGISTRY[name] = cls
        logger.debug(
            "scraper_plugin_registered",
            name=name,
            supports=cls.supports,
            requires_role=requires_role,
            needs_browser=needs_browser,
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
    """
    return [cls for cls in _REGISTRY.values() if cls.can_handle(intent_type) and cls.role_satisfied_by(caller_role)]


def list_plugins() -> dict[str, type[BaseScraper]]:
    """Snapshot of the registry — primarily for tests + the boot-time hook."""
    return dict(_REGISTRY)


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
