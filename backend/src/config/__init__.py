"""Static configuration: JSON rule files loaded once at import time."""

from src.config.loader import get_etl_rules, get_minimization_rules

__all__ = ["get_etl_rules", "get_minimization_rules"]
