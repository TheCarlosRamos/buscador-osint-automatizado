"""Observability surface — SIEM emitter, metrics adapters, etc."""

from src.observability.wazuh import WazuhEmitter

__all__ = ["WazuhEmitter"]
