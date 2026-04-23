from unittest.mock import MagicMock, patch

from src.config import Settings


def test_load_vault_secrets():
    with patch("src.config.VaultClient") as mock_vault_class:
        mock_vault_instance = MagicMock()
        mock_vault_class.return_value = mock_vault_instance

        mock_vault_instance.get_rag_secrets.return_value = {
            "NEO4J_PASSWORD": "vault_password",
            "MINIO_SECRET_KEY": "vault_minio_key",
            "NON_EXISTENT_SETTING": "should_be_ignored",
        }

        test_settings = Settings()

        assert test_settings.NEO4J_PASSWORD == "password"
        assert test_settings.MINIO_SECRET_KEY == "minioadmin"

        test_settings.load_vault_secrets()

        assert test_settings.NEO4J_PASSWORD == "vault_password"
        assert test_settings.MINIO_SECRET_KEY == "vault_minio_key"
        has_val = hasattr(test_settings, "NON_EXISTENT_SETTING")
        assert not has_val or test_settings.NON_EXISTENT_SETTING != "should_be_ignored"

        mock_vault_instance.get_rag_secrets.assert_called_once()


def test_load_vault_secrets_no_secrets():
    with patch("src.config.VaultClient") as mock_vault_class:
        mock_vault_instance = MagicMock()
        mock_vault_class.return_value = mock_vault_instance
        mock_vault_instance.get_rag_secrets.return_value = {}

        test_settings = Settings()
        test_settings.load_vault_secrets()

        assert test_settings.NEO4J_PASSWORD == "password"
        assert test_settings.MINIO_SECRET_KEY == "minioadmin"
