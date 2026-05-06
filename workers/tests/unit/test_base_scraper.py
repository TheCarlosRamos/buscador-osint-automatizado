"""Unit tests for the BaseScraper abstract base."""

from __future__ import annotations

import pytest

from workers.shared.base_scraper import BaseScraper


@pytest.mark.unit
class TestCanHandle:
    def test_returns_true_for_supported_intent(self):
        class Plugin(BaseScraper):
            name = "p"
            supports = ["NAME", "EMAIL"]

            def search(self, intent):
                return []

        assert Plugin.can_handle("NAME") is True
        assert Plugin.can_handle("EMAIL") is True

    def test_returns_false_for_unsupported_intent(self):
        class Plugin(BaseScraper):
            name = "p"
            supports = ["NAME"]

            def search(self, intent):
                return []

        assert Plugin.can_handle("CPF") is False
        assert Plugin.can_handle("PHONE") is False


@pytest.mark.unit
class TestRoleSatisfiedBy:
    def test_caller_with_higher_role_passes(self):
        class Plugin(BaseScraper):
            name = "p"
            supports = ["CPF"]
            requires_role = "SUPERVISOR"

            def search(self, intent):
                return []

        assert Plugin.role_satisfied_by("ADMINISTRATOR") is True
        assert Plugin.role_satisfied_by("SUPERVISOR") is True

    def test_caller_with_lower_role_fails(self):
        class Plugin(BaseScraper):
            name = "p"
            supports = ["CPF"]
            requires_role = "SUPERVISOR"

            def search(self, intent):
                return []

        assert Plugin.role_satisfied_by("INVESTIGATOR") is False

    def test_unknown_role_fails_closed(self):
        class Plugin(BaseScraper):
            name = "p"
            supports = ["NAME"]
            requires_role = "INVESTIGATOR"

            def search(self, intent):
                return []

        # Unknown caller role → fail-closed: no privilege.
        assert Plugin.role_satisfied_by("HACKER") is False
        # Unknown required role → also fail-closed (would be a config bug).

        class Misconfigured(BaseScraper):
            name = "m"
            supports = ["NAME"]
            requires_role = "SUPERROOT"

            def search(self, intent):
                return []

        assert Misconfigured.role_satisfied_by("ADMINISTRATOR") is False


@pytest.mark.unit
def test_abstract_search_must_be_overridden():
    """Cannot instantiate a subclass that doesn't implement ``search``."""
    with pytest.raises(TypeError):
        BaseScraper()  # type: ignore[abstract]
