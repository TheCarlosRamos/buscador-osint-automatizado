from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.core.vault import VaultClient

load_dotenv()


class Settings(BaseSettings):
    # Neo4j
    NEO4J_URI: str = Field(default="bolt://localhost:7687")
    NEO4J_USER: str = Field(default="neo4j")
    NEO4J_PASSWORD: str = Field(default="password")  # noqa: S105

    # Qdrant
    QDRANT_HOST: str = Field(default="localhost")
    QDRANT_PORT: int = Field(default=6333)

    # Redis
    REDIS_URL: str = Field(default="redis://localhost:6380/0")

    # MinIO
    MINIO_ENDPOINT_URL: str = Field(default="http://localhost:9000")
    MINIO_ACCESS_KEY: str = Field(default="minioadmin")
    MINIO_SECRET_KEY: str = Field(default="minioadmin")  # noqa: S105
    MINIO_BUCKET_NAME: str = Field(default="scraps")
    MINIO_REGION_NAME: str = Field(default="us-east-1")

    # Chunking
    CHUNK_SIZE: int = Field(default=512)
    CHUNK_OVERLAP: int = Field(default=0)

    # Models
    EMBEDDING_MODEL_NAME: str = Field(default="paraphrase-multilingual-MiniLM-L12-v2")
    LLM_MODEL_NAME: str = Field(default="llama3.1:8b")
    OLLAMA_BASE_URL: str = Field(default="http://localhost:11434")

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
settings.load_vault_secrets()
