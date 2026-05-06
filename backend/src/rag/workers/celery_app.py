"""Compatibility alias for RAG imports that need the shared backend Celery app."""

from src.core.celery_app import app as celery_app

__all__ = ["celery_app"]
