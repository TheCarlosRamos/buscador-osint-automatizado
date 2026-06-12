"""Hash chain utilities for audit log integrity verification (#183).

Provides functions to compute and verify SHA-256 hash chains for audit logs.
Each row's hash is computed as SHA-256(prev_hash || canonical_json(row_data)),
where canonical_json ensures deterministic ordering for reproducible results.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from database.models import AuditLog

# Sentinel value for the first hash in the chain (after migration 0030)
CHAIN_START_SENTINEL = hashlib.sha256(b"CHAIN_START").hexdigest()


def compute_row_hash(prev_hash: str, row_data: dict[str, Any]) -> str:
    """Compute SHA-256(prev_hash || canonical_json(row_data)).

    Args:
        prev_hash: The SHA-256 hash of the previous row (or CHAIN_START_SENTINEL).
        row_data: Hashable fields from the current audit row (excludes prev_hash, row_hash).

    Returns:
        The SHA-256 hex digest of the combined input.
    """
    canonical_json = json.dumps(row_data, separators=(",", ":"), sort_keys=True)
    combined = (prev_hash + canonical_json).encode("utf-8")
    return hashlib.sha256(combined).hexdigest()


def serialize_audit_row(row: AuditLog) -> dict[str, Any]:
    """Extract hashable fields from an audit row for hash computation.

    Excludes prev_hash and row_hash from the serialization so they do not
    participate in the hash computation. Converts datetime objects to ISO
    format strings for deterministic JSON serialization.

    Args:
        row: An AuditLog SQLAlchemy model instance.

    Returns:
        A dict of serializable fields, excluding hash columns and None values.
    """
    hashable_fields: dict[str, Any] = {}

    # Fields to include in the hash (order and types consistent).
    # The database-assigned primary key is intentionally excluded so the
    # hash can be computed before INSERT and remain stable across restores.
    for field_name in (
        "search_id",
        "actor",
        "action",
        "entity_type",
        "entity_id",
        "evidence_id",
        "user_id",
        "target_table",
        "source_ip",
        "user_agent",
        "payload",
        "created_at",
    ):
        value = getattr(row, field_name, None)
        if value is not None:
            # Convert datetime to ISO format string for JSON serialization
            if hasattr(value, "isoformat"):
                hashable_fields[field_name] = value.isoformat()
            else:
                hashable_fields[field_name] = value

    return hashable_fields


def get_latest_row_hash(rows: list[Any]) -> str:
    """Get the row_hash of the most recent audit row.

    Used to seed the prev_hash for the next row in the chain.

    Args:
        rows: A list of AuditLog rows (typically from a DB query).

    Returns:
        The row_hash of the most recent row, or CHAIN_START_SENTINEL if empty.
    """
    if not rows:
        return CHAIN_START_SENTINEL
    # Rows should be ordered oldest-to-newest; take the last element.
    latest = rows[-1]
    return latest.row_hash if hasattr(latest, "row_hash") else str(latest)


def verify_hash_chain(
    rows: list[AuditLog],
    *,
    initial_prev_hash: str | None = None,
) -> tuple[bool, str]:
    """Verify the integrity of a hash chain.

    Walks through the rows in order and recomputes each row_hash to ensure
    it matches the stored value. Returns success only if all rows verify.

    Args:
        rows: A list of AuditLog rows ordered chronologically (oldest first).
        initial_prev_hash: Expected ``prev_hash`` for the first row in ``rows``.
            Use ``None`` for a full-table verification from the chain origin
            (sentinel). For a filtered window, pass the ``row_hash`` of the
            global predecessor of ``rows[0]`` so links that continue from
            outside the window still validate.

    Returns:
        A tuple (is_valid, message) where is_valid is True if all hashes
        verify, and message describes any tampering detected.
    """
    if not rows:
        return True, "Empty chain (no rows to verify)"

    prev_hash = CHAIN_START_SENTINEL if initial_prev_hash is None else initial_prev_hash
    for i, row in enumerate(rows):
        row_data = serialize_audit_row(row)
        expected_hash = compute_row_hash(prev_hash, row_data)

        if row.row_hash != expected_hash:
            return (
                False,
                f"Hash mismatch at row {i} (id={row.id}): expected {expected_hash}, got {row.row_hash}",
            )

        if row.prev_hash != prev_hash:
            return (
                False,
                f"Prev-hash mismatch at row {i} (id={row.id}): expected {prev_hash}, got {row.prev_hash}",
            )

        prev_hash = row.row_hash

    return True, "All hashes verified successfully"


def verify_rows_with_anchors(
    rows: list[AuditLog],
    expected_prev_hashes: list[str],
) -> tuple[bool, str]:
    """Verify a **non-contiguous** set of audit rows (e.g. filtered by actor).

    :func:`verify_hash_chain` threads ``prev_hash`` from one returned row to
    the next, which is only correct when the rows are consecutive in the
    global chain. When the window is sparse — for instance an ``actor`` filter
    that skips over other actors' rows — ``rows[i].prev_hash`` points at a
    global predecessor that is **not** in the set, so the threaded comparison
    always fails and reports false tampering (#338).

    This verifier instead checks each row against its own anchor: the
    ``row_hash`` of that row's true global predecessor (resolved by the caller
    via :func:`src.audit.service.resolve_chain_anchor_prev_hash`). For each
    row it asserts both that the stored ``prev_hash`` matches the global
    predecessor (chain linkage intact) and that ``row_hash`` recomputes from
    the stored ``prev_hash`` and the row content (no content tampering).

    Args:
        rows: AuditLog rows ordered by ``(created_at, id)`` ascending.
        expected_prev_hashes: ``expected_prev_hashes[i]`` is the ``row_hash`` of
            the global predecessor of ``rows[i]`` (or the chain-start sentinel
            when ``rows[i]`` is the very first row in the table).

    Returns:
        A tuple (is_valid, message).
    """
    if not rows:
        return True, "Empty chain (no rows to verify)"
    if len(expected_prev_hashes) != len(rows):
        raise ValueError("expected_prev_hashes must have the same length as rows")

    for i, (row, expected_prev) in enumerate(zip(rows, expected_prev_hashes, strict=True)):
        if row.prev_hash != expected_prev:
            return (
                False,
                f"Prev-hash mismatch at row {i} (id={row.id}): expected {expected_prev}, got {row.prev_hash}",
            )

        row_data = serialize_audit_row(row)
        expected_hash = compute_row_hash(row.prev_hash, row_data)
        if row.row_hash != expected_hash:
            return (
                False,
                f"Hash mismatch at row {i} (id={row.id}): expected {expected_hash}, got {row.row_hash}",
            )

    return True, "All hashes verified successfully"
