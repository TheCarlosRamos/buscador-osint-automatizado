from unittest.mock import MagicMock, patch

from src.rag.config import Settings


def test_openrouter_defaults_are_configured():
    test_settings = Settings()

    assert test_settings.LLM_PROVIDER == "openrouter"
    assert test_settings.OPENROUTER_MODEL == "mistralai/mistral-small-2603"
    assert test_settings.OPENROUTER_BASE_URL == "https://openrouter.ai/api/v1"


def test_load_vault_secrets():
    with patch("src.rag.config.VaultClient") as mock_vault_class:
        mock_vault_instance = MagicMock()
        mock_vault_class.return_value = mock_vault_instance

        mock_vault_instance.get_rag_secrets.return_value = {
            "SEAWEEDFS_SECRET_KEY": "vault_seaweedfs_key",
            "NON_EXISTENT_SETTING": "should_be_ignored",
        }

        test_settings = Settings()

        assert test_settings.SEAWEEDFS_SECRET_KEY == ""

        test_settings.load_vault_secrets()

        assert test_settings.SEAWEEDFS_SECRET_KEY == "vault_seaweedfs_key"
        has_val = hasattr(test_settings, "NON_EXISTENT_SETTING")
        assert not has_val or test_settings.NON_EXISTENT_SETTING != "should_be_ignored"

        mock_vault_instance.get_rag_secrets.assert_called_once()


def test_load_vault_secrets_no_secrets():
    with patch("src.rag.config.VaultClient") as mock_vault_class:
        mock_vault_instance = MagicMock()
        mock_vault_class.return_value = mock_vault_instance
        mock_vault_instance.get_rag_secrets.return_value = {}

        test_settings = Settings()
        test_settings.load_vault_secrets()

        assert test_settings.SEAWEEDFS_SECRET_KEY == ""
