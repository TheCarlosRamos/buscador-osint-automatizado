from threading import Lock

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.core.vault import VaultClient

load_dotenv()
_vault_secrets_lock = Lock()
_vault_secrets_loaded = False


class Settings(BaseSettings):
    # Qdrant
    QDRANT_HOST: str = Field(default="localhost")
    QDRANT_PORT: int = Field(default=6333)

    # Redis
    REDIS_URL: str = Field(default="redis://localhost:6379/0")

    # SeaweedFS (S3 API)
    SEAWEEDFS_ENDPOINT_URL: str = Field(default="http://localhost:8333")
    SEAWEEDFS_ACCESS_KEY: str = Field(default="")
    SEAWEEDFS_SECRET_KEY: str = Field(default="")  # noqa: S105
    SEAWEEDFS_BUCKET_NAME: str = Field(default="scraps")
    SEAWEEDFS_REGION_NAME: str = Field(default="us-east-1")

    # Chunking
    CHUNK_SIZE: int = Field(default=512)
    CHUNK_OVERLAP: int = Field(default=0)

    # Models
    EMBEDDING_MODEL_NAME: str = Field(default="paraphrase-multilingual-MiniLM-L12-v2")
    LLM_PROVIDER: str = Field(default="openrouter")
    OPENROUTER_API_KEY: str = Field(default="", repr=False)
    OPENROUTER_MODEL: str = Field(default="mistralai/mistral-small-2603")
    OPENROUTER_BASE_URL: str = Field(default="https://openrouter.ai/api/v1")
    OPENROUTER_HTTP_REFERER: str = Field(default="")
    OPENROUTER_APP_TITLE: str = Field(default="Buscador OSINT Automatizado")
    LLM_TIMEOUT_SECONDS: float = Field(default=30.0)
    LLM_SUMMARY_TIMEOUT_SECONDS: float = Field(default=600.0)
    LLM_SUMMARY_NUM_PREDICT: int = Field(default=192, ge=32, le=384)
    LLM_NUM_PREDICT: int = Field(default=384)
    LLM_POST_EXPLANATION_LIMIT: int = Field(default=5)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    def load_vault_secrets(self):
        """
        Overrides settings with secrets from Vault if available.
        Follows the pattern from backend/src/core/vault.py
        """
        vault = VaultClient()
        secrets = vault.get_rag_secrets()
        if secrets:
            for key, value in secrets.items():
                if hasattr(self, key):
                    setattr(self, key, value)


settings = Settings()


def load_vault_secrets_once() -> None:
    global _vault_secrets_loaded
    if _vault_secrets_loaded:
        return
    with _vault_secrets_lock:
        if _vault_secrets_loaded:
            return
        settings.load_vault_secrets()
        _vault_secrets_loaded = True
