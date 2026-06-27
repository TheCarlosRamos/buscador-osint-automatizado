"""Unit tests for the plugin registry — issue #23."""

from __future__ import annotations

import pytest

from workers.shared.base_scraper import BaseScraper
from workers.shared.registry import (
    _reset_for_tests,
    discover_plugins,
    get_plugin,
    list_active_plugins,
    list_plugins,
    list_registrable_plugins,
    scraper_plugin,
    select_for_query,
)


def _make_plugin(
    name: str,
    *,
    supports: list[str],
    requires_role: str = "INVESTIGATOR",
    requires_residential_proxy: bool = False,
):
    @scraper_plugin(
        name=name,
        supports=supports,
        requires_role=requires_role,
        requires_residential_proxy=requires_residential_proxy,
    )
    class Plugin(BaseScraper):
        def search(self, intent):
            return []

    return Plugin


@pytest.mark.unit
class TestRegistration:
    def test_decorator_registers_metadata_on_class(self):
        cls = _make_plugin("alpha", supports=["NAME"], requires_role="SUPERVISOR")

        assert cls.name == "alpha"
        assert cls.supports == ["NAME"]
        assert cls.requires_role == "SUPERVISOR"
        assert cls.needs_browser is False

    def test_decorator_supports_keyword_needs_browser(self):
        @scraper_plugin(name="beta", supports=["NAME"], needs_browser=True)
        class Plugin(BaseScraper):
            def search(self, intent):
                return []

        assert Plugin.needs_browser is True

    def test_get_plugin_returns_registered_class(self):
        cls = _make_plugin("gamma", supports=["NAME"])
        assert get_plugin("gamma") is cls

    def test_get_plugin_returns_none_for_missing(self):
        assert get_plugin("does_not_exist") is None

    def test_re_registering_same_name_with_different_class_raises(self):
        _make_plugin("delta", supports=["NAME"])

        with pytest.raises(ValueError, match="already registered"):

            @scraper_plugin(name="delta", supports=["NAME"])
            class Other(BaseScraper):
                def search(self, intent):
                    return []

    def test_re_registering_same_class_is_idempotent(self):
        @scraper_plugin(name="epsilon", supports=["NAME"])
        class Plugin(BaseScraper):
            def search(self, intent):
                return []

        # Re-applying the same decorator on the same class object: no raise.
        scraper_plugin(name="epsilon", supports=["NAME"])(Plugin)
        assert get_plugin("epsilon") is Plugin


@pytest.mark.unit
class TestSelectForQuery:
    def test_filters_by_intent_type(self):
        _make_plugin("zeta", supports=["NAME", "EMAIL"])
        _make_plugin("eta", supports=["CPF"])

        names_only = {cls.name for cls in select_for_query("NAME")}
        cpf_only = {cls.name for cls in select_for_query("CPF")}

        assert names_only == {"zeta"}
        assert cpf_only == {"eta"}

    def test_filters_by_caller_role(self):
        _make_plugin("low", supports=["NAME"], requires_role="INVESTIGATOR")
        _make_plugin("high", supports=["NAME"], requires_role="SUPERVISOR")

        for_investigator = {cls.name for cls in select_for_query("NAME", caller_role="INVESTIGATOR")}
        for_supervisor = {cls.name for cls in select_for_query("NAME", caller_role="SUPERVISOR")}

        assert for_investigator == {"low"}
        assert for_supervisor == {"low", "high"}

    def test_returns_empty_when_no_plugins_match(self):
        _make_plugin("only", supports=["NAME"])
        assert select_for_query("PHONE") == []


@pytest.mark.unit
def test_list_plugins_returns_snapshot_copy():
    _make_plugin("snap", supports=["NAME"])
    snapshot = list_plugins()
    assert "snap" in snapshot

    _reset_for_tests()
    # Snapshot is unaffected by the reset.
    assert "snap" in snapshot


@pytest.mark.unit
def test_discover_plugins_imports_scraper_modules():
    """``discover_plugins`` must import every module under ``workers.scrapers``."""
    plugins = discover_plugins()
    # The StubScraper ships with the package and must always be discovered.
    assert "stub" in plugins


@pytest.mark.unit
class TestResidentialProxyFilter:
    """``requires_residential_proxy`` gating — Tor MVP / #198."""

    def test_decorator_records_flag(self):
        cls = _make_plugin("blocked-by-tor", supports=["NAME"], requires_residential_proxy=True)
        assert cls.requires_residential_proxy is True

    def test_default_flag_is_false(self):
        cls = _make_plugin("tor-friendly", supports=["NAME"])
        assert cls.requires_residential_proxy is False

    def test_select_for_query_filters_residential_when_disabled(self, monkeypatch):
        monkeypatch.delenv("RESIDENTIAL_PROXY_ENABLED", raising=False)
        _make_plugin("tor-ok", supports=["NAME"])
        _make_plugin("tor-blocked", supports=["NAME"], requires_residential_proxy=True)

        names = {cls.name for cls in select_for_query("NAME", caller_role="INVESTIGATOR")}
        assert names == {"tor-ok"}

    def test_select_for_query_keeps_residential_when_enabled(self, monkeypatch):
        monkeypatch.setenv("RESIDENTIAL_PROXY_ENABLED", "true")
        _make_plugin("tor-ok", supports=["NAME"])
        _make_plugin("tor-blocked", supports=["NAME"], requires_residential_proxy=True)

        names = {cls.name for cls in select_for_query("NAME", caller_role="INVESTIGATOR")}
        assert names == {"tor-ok", "tor-blocked"}

    def test_list_active_plugins_skips_residential_by_default(self, monkeypatch):
        monkeypatch.delenv("RESIDENTIAL_PROXY_ENABLED", raising=False)
        _make_plugin("tor-ok", supports=["NAME"])
        _make_plugin("tor-blocked", supports=["NAME"], requires_residential_proxy=True)

        assert set(list_active_plugins()) == {"tor-ok"}

    def test_list_active_plugins_includes_residential_when_enabled(self, monkeypatch):
        monkeypatch.setenv("RESIDENTIAL_PROXY_ENABLED", "TRUE")  # case-insensitive
        _make_plugin("tor-ok", supports=["NAME"])
        _make_plugin("tor-blocked", supports=["NAME"], requires_residential_proxy=True)

        assert set(list_active_plugins()) == {"tor-ok", "tor-blocked"}

    def test_unrecognised_env_value_treated_as_false(self, monkeypatch):
        monkeypatch.setenv("RESIDENTIAL_PROXY_ENABLED", "yes-please")
        _make_plugin("tor-ok", supports=["NAME"])
        _make_plugin("tor-blocked", supports=["NAME"], requires_residential_proxy=True)

        assert set(list_active_plugins()) == {"tor-ok"}

    def test_registrable_includes_residential_even_when_disabled(self, monkeypatch):
        # #384/#400: residential-only plugins must still be registered so the
        # backend Source row learns ``requires_residential_proxy=True`` and the
        # orchestration fan-out can filter them — unlike ``list_active_plugins``.
        monkeypatch.delenv("RESIDENTIAL_PROXY_ENABLED", raising=False)
        _make_plugin("tor-ok", supports=["NAME"])
        _make_plugin("tor-blocked", supports=["NAME"], requires_residential_proxy=True)

        assert set(list_active_plugins()) == {"tor-ok"}
        assert set(list_registrable_plugins()) == {"tor-ok", "tor-blocked"}

    def test_registrable_excludes_stub_when_disabled(self, monkeypatch):
        monkeypatch.delenv("ENABLE_STUB_SCRAPER", raising=False)
        _make_plugin("stub", supports=["NAME"])
        _make_plugin("tor-blocked", supports=["NAME"], requires_residential_proxy=True)

        # Stub stays out (would otherwise create an active stub Source row);
        # the residential plugin is still registrable.
        assert set(list_registrable_plugins()) == {"tor-blocked"}
