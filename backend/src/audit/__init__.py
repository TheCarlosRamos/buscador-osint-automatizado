"""Audit-trail service (issue #75).

Public surface — strictly append-only. The module exposes:

- :func:`record_audit` — insert a single audit row
- :func:`get_history_by_user` — look up actions by a specific user
- :func:`get_history_by_record` — chain-of-custody for a target record
- :func:`get_history_by_evidence` — chain-of-custody for a specific evidence

There are intentionally no ``update_*`` or ``delete_*`` exports — the
``audit_logs`` table is an append-only LGPD-compliance trail enforced both at
the application layer (this module) and the database layer (the trigger from
migration 0005 / #26-B). ``record_audit`` is the only mutation primitive.
"""

from src.audit.service import (
    get_history_by_evidence,
    get_history_by_record,
    get_history_by_user,
    list_audit_logs,
    record_audit,
)

__all__ = [
    "get_history_by_evidence",
    "get_history_by_record",
    "get_history_by_user",
    "list_audit_logs",
    "record_audit",
]
