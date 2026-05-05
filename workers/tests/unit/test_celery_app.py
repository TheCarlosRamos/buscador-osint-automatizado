"""Smoke tests for the Celery app + boot hook — issue #23."""

from __future__ import annotations

import pytest


@pytest.mark.unit
def test_celery_app_imports_clean():
    """Importing the module must not raise (e.g. due to a broken plugin)."""
    from workers.celery_app import app

    assert app.main == "buscador_osint_workers"
    assert app.conf.task_default_queue == "scrapers"


@pytest.mark.unit
def test_bootstrap_plugin_hook_runs_discovery(monkeypatch):
    """``_bootstrap_plugins`` must call ``discover_plugins`` and log the count."""
    captured = {}

    def fake_discover():
        captured["called"] = True
        return {"stub": object()}

    import workers.shared.registry as reg
    from workers.celery_app import _bootstrap_plugins

    monkeypatch.setattr(reg, "discover_plugins", fake_discover)

    _bootstrap_plugins()

    assert captured.get("called") is True
