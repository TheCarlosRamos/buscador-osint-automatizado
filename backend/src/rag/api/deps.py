"""RAG API dependencies backed by the shared backend auth stack."""

from src.auth.dependencies import get_current_user, require_role

__all__ = ["get_current_user", "require_role"]
