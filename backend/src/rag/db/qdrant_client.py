from threading import Lock

from qdrant_client import QdrantClient

from src.rag.config import settings

_client: QdrantClient | None = None
_client_lock = Lock()


def get_qdrant_client() -> QdrantClient:
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = QdrantClient(
                    host=settings.QDRANT_HOST,
                    port=settings.QDRANT_PORT,
                    check_compatibility=False,
                )
    return _client


def close_qdrant_client() -> None:
    global _client
    with _client_lock:
        if _client is not None:
            _client.close()
            _client = None
