"""Shared test fixtures for workers tests."""

from __future__ import annotations

import pytest

from workers.shared.registry import _reset_for_tests


@pytest.fixture(autouse=True)
def _isolate_plugin_registry():
    """Reset the plugin registry before AND after each test.

    Plugins register at module-import time. Without isolation, the order in
    which test modules import scraper modules would change which plugins
    are visible — flaky and infuriating to debug.
    """
    _reset_for_tests()
    yield
    _reset_for_tests()
