"""Unit tests for audit log hash chain verification (issue #183)."""

from __future__ import annotations

from datetime import UTC, datetime

from database.models import AuditLog
from src.audit.hash_chain import (
    CHAIN_START_SENTINEL,
    compute_row_hash,
    serialize_audit_row,
    verify_hash_chain,
    verify_rows_with_anchors,
)


def _attach_hash(row: AuditLog, prev_hash: str) -> AuditLog:
    row.prev_hash = prev_hash
    row.row_hash = compute_row_hash(prev_hash, serialize_audit_row(row))
    return row


class TestComputeRowHash:
    """Tests for compute_row_hash function."""

    def test_compute_row_hash_deterministic(self):
        """Same inputs produce same hash."""
        prev = "abc123"
        data = {"id": 1, "action": "test"}

        hash1 = compute_row_hash(prev, data)
        hash2 = compute_row_hash(prev, data)

        assert hash1 == hash2
        assert len(hash1) == 64  # SHA-256 hex digest

    def test_compute_row_hash_changes_with_prev(self):
        """Different prev_hash produces different row_hash."""
        data = {"id": 1, "action": "test"}

        hash1 = compute_row_hash("prev1", data)
        hash2 = compute_row_hash("prev2", data)

        assert hash1 != hash2

    def test_compute_row_hash_changes_with_data(self):
        """Different data produces different row_hash."""
        prev = "abc123"

        hash1 = compute_row_hash(prev, {"id": 1, "action": "test"})
        hash2 = compute_row_hash(prev, {"id": 1, "action": "test2"})

        assert hash1 != hash2

    def test_compute_row_hash_order_independent(self):
        """JSON field order doesn't matter (canonical serialization)."""
        prev = "abc123"
        data1 = {"z": 3, "a": 1, "m": 2}
        data2 = {"a": 1, "m": 2, "z": 3}

        hash1 = compute_row_hash(prev, data1)
        hash2 = compute_row_hash(prev, data2)

        assert hash1 == hash2

    def test_compute_row_hash_with_none_values(self):
        """None values are included in hash computation."""
        prev = "abc123"
        data = {"id": 1, "value": None}

        hash_result = compute_row_hash(prev, data)

        assert len(hash_result) == 64
        assert isinstance(hash_result, str)


class TestSerializeAuditRow:
    """Tests for serialize_audit_row function."""

    def test_serialize_excludes_hash_columns(self):
        """prev_hash and row_hash are excluded from serialization."""
        row = AuditLog(
            id=1,
            actor="user:1",
            action="test",
            entity_type="test_table",
            entity_id="123",
            target_table="test_table",
            payload={"key": "value"},
            prev_hash="abc123",
            row_hash="def456",
            created_at=datetime.now(UTC),
        )

        serialized = serialize_audit_row(row)

        assert "prev_hash" not in serialized
        assert "row_hash" not in serialized
        assert "id" not in serialized
        assert "actor" in serialized
        assert "payload" in serialized

    def test_serialize_includes_all_fields(self):
        """All non-hash fields are included."""
        row = AuditLog(
            id=42,
            actor="system:etl",
            action="etl.start",
            entity_type="etl_runs",
            entity_id="512",
            target_table="etl_runs",
            evidence_id=None,
            user_id=None,
            source_ip="10.0.0.1",
            user_agent="curl/7.68.0",
            payload={"run_id": 512},
            prev_hash=CHAIN_START_SENTINEL,
            row_hash="unused",
            created_at=datetime(2026, 5, 12, 14, 35, 0, tzinfo=UTC),
        )

        serialized = serialize_audit_row(row)

        assert "id" not in serialized
        assert serialized["actor"] == "system:etl"
        assert serialized["action"] == "etl.start"
        assert serialized["payload"] == {"run_id": 512}
        assert serialized["created_at"] == "2026-05-12T14:35:00+00:00"

    def test_serialize_datetime_to_iso(self):
        """Datetime objects are converted to ISO format."""
        dt = datetime(2026, 5, 12, 14, 35, 0, tzinfo=UTC)
        row = AuditLog(
            id=1,
            actor="user:1",
            action="test",
            target_table="test",
            payload={},
            prev_hash="abc",
            row_hash="def",
            created_at=dt,
        )

        serialized = serialize_audit_row(row)

        assert serialized["created_at"] == "2026-05-12T14:35:00+00:00"
        assert isinstance(serialized["created_at"], str)


class TestVerifyHashChain:
    """Tests for verify_hash_chain function."""

    def test_verify_empty_chain(self):
        """Empty chain verifies successfully."""
        is_valid, message = verify_hash_chain([])

        assert is_valid is True
        assert "Empty" in message

    def test_verify_single_row_chain(self):
        """Single row with correct hash verifies."""
        prev_hash = CHAIN_START_SENTINEL
        row = _attach_hash(
            AuditLog(
                id=1,
                actor="user:1",
                action="test",
                target_table="test_table",
                entity_id="1",
                payload={},
                created_at=datetime.now(UTC),
            ),
            prev_hash,
        )

        is_valid, message = verify_hash_chain([row])

        assert is_valid is True

    def test_verify_detects_row_hash_mismatch(self):
        """Tampering with row_hash is detected."""
        prev_hash = CHAIN_START_SENTINEL
        wrong_hash = "0" * 64

        row = AuditLog(
            id=1,
            actor="user:1",
            action="test",
            target_table="test_table",
            entity_id="1",
            payload={},
            prev_hash=prev_hash,
            row_hash=wrong_hash,  # Tampered!
            created_at=datetime.now(UTC),
        )

        is_valid, message = verify_hash_chain([row])

        assert is_valid is False
        assert "expected" in message.lower()
        assert "Hash mismatch" in message

    def test_verify_detects_prev_hash_mismatch(self):
        """Tampering with prev_hash is detected."""
        prev_hash = CHAIN_START_SENTINEL
        wrong_prev = "1" * 64
        row = _attach_hash(
            AuditLog(
                id=1,
                actor="user:1",
                action="test",
                target_table="test_table",
                entity_id="1",
                payload={},
                created_at=datetime.now(UTC),
            ),
            prev_hash,
        )
        row.prev_hash = wrong_prev

        is_valid, message = verify_hash_chain([row])

        assert is_valid is False
        assert "Prev-hash mismatch" in message

    def test_verify_chain_of_multiple_rows(self):
        """Correctly linked chain of multiple rows verifies."""
        rows = []
        prev_hash = CHAIN_START_SENTINEL

        for i in range(1, 4):
            row = _attach_hash(
                AuditLog(
                    id=i,
                    actor=f"user:{i}",
                    action=f"test{i}",
                    target_table="test_table",
                    entity_id=str(i),
                    payload={},
                    created_at=datetime.now(UTC),
                ),
                prev_hash,
            )
            rows.append(row)
            prev_hash = row.row_hash

        is_valid, message = verify_hash_chain(rows)

        assert is_valid is True

    def test_verify_detects_missing_link(self):
        """Missing link in chain is detected (wrong prev_hash in middle row)."""
        # First row
        prev_hash = CHAIN_START_SENTINEL
        row1 = _attach_hash(
            AuditLog(
                id=1,
                actor="user:1",
                action="test1",
                target_table="test_table",
                entity_id="1",
                payload={},
                created_at=datetime.now(UTC),
            ),
            prev_hash,
        )

        # Second row with WRONG prev_hash (tampering)
        wrong_prev = "9" * 64  # Not row1.row_hash
        row2 = _attach_hash(
            AuditLog(
                id=2,
                actor="user:2",
                action="test2",
                target_table="test_table",
                entity_id="2",
                payload={},
                created_at=datetime.now(UTC),
            ),
            row1.row_hash,
        )
        row2.prev_hash = wrong_prev

        is_valid, message = verify_hash_chain([row1, row2])

        assert is_valid is False
        assert "Prev-hash mismatch" in message

    def test_verify_subchain_without_anchor_fails(self):
        """A middle slice must not verify with the global sentinel only."""
        rows: list[AuditLog] = []
        prev_hash = CHAIN_START_SENTINEL
        for i in range(1, 4):
            row = AuditLog(
                id=i,
                actor=f"user:{i}",
                action=f"act{i}",
                target_table="t",
                entity_id=str(i),
                payload={},
                prev_hash=prev_hash,
                row_hash="",
                created_at=datetime(2026, 1, i, 12, 0, 0, tzinfo=UTC),
            )
            rows.append(_attach_hash(row, prev_hash))
            prev_hash = row.row_hash

        is_valid, message = verify_hash_chain(rows[1:])

        assert is_valid is False
        assert "mismatch" in message.lower()

    def test_verify_subchain_with_anchor_succeeds(self):
        """Anchored to the predecessor of the first row in the slice."""
        rows: list[AuditLog] = []
        prev_hash = CHAIN_START_SENTINEL
        for i in range(1, 4):
            row = AuditLog(
                id=i,
                actor=f"user:{i}",
                action=f"act{i}",
                target_table="t",
                entity_id=str(i),
                payload={},
                prev_hash=prev_hash,
                row_hash="",
                created_at=datetime(2026, 1, i, 12, 0, 0, tzinfo=UTC),
            )
            rows.append(_attach_hash(row, prev_hash))
            prev_hash = row.row_hash

        anchor = rows[0].row_hash
        is_valid, message = verify_hash_chain(rows[1:], initial_prev_hash=anchor)

        assert is_valid is True
        assert "verified" in message.lower()


class TestVerifyRowsWithAnchors:
    """Tests for verify_rows_with_anchors — the non-contiguous (filtered) path (#338)."""

    @staticmethod
    def _build_global_chain() -> list[AuditLog]:
        """Four rows alternating actors a/b/a/b, linked as one global chain."""
        rows: list[AuditLog] = []
        prev_hash = CHAIN_START_SENTINEL
        for i in range(1, 5):
            row = AuditLog(
                id=i,
                actor="user:a" if i % 2 == 1 else "user:b",
                action=f"act{i}",
                target_table="t",
                entity_id=str(i),
                payload={},
                prev_hash=prev_hash,
                row_hash="",
                created_at=datetime(2026, 1, i, 12, 0, 0, tzinfo=UTC),
            )
            rows.append(_attach_hash(row, prev_hash))
            prev_hash = row.row_hash
        return rows

    def test_threaded_verify_false_positive_on_actor_filter(self):
        """Reproduces the bug: threading prev_hash across a sparse set fails."""
        chain = self._build_global_chain()
        # Filter to actor "user:a" → rows 1 and 3 (ids 1, 3), non-adjacent.
        filtered = [chain[0], chain[2]]

        anchor = filtered[0].prev_hash  # global predecessor of the first row
        is_valid, _ = verify_hash_chain(filtered, initial_prev_hash=anchor)

        assert is_valid is False  # false tampering — exactly what #338 reported

    def test_per_row_anchors_verify_sparse_set(self):
        """Anchoring each row to its true global predecessor verifies cleanly."""
        chain = self._build_global_chain()
        filtered = [chain[0], chain[2]]
        # Global predecessor row_hash for each filtered row.
        anchors = [chain[0].prev_hash, chain[1].row_hash]

        is_valid, message = verify_rows_with_anchors(filtered, anchors)

        assert is_valid is True
        assert "verified" in message.lower()

    def test_detects_content_tampering_in_sparse_set(self):
        """A mutated row body is still caught with per-row anchors."""
        chain = self._build_global_chain()
        filtered = [chain[0], chain[2]]
        anchors = [chain[0].prev_hash, chain[1].row_hash]
        # Tamper the second filtered row's content without recomputing its hash.
        filtered[1].action = "tampered"

        is_valid, message = verify_rows_with_anchors(filtered, anchors)

        assert is_valid is False
        assert "mismatch" in message.lower()

    def test_empty_set_is_valid(self):
        is_valid, _ = verify_rows_with_anchors([], [])
        assert is_valid is True


class TestChainStartSentinel:
    """Tests for CHAIN_START_SENTINEL constant."""

    def test_chain_start_is_sha256_of_sentinel_string(self):
        """Sentinel is deterministic SHA-256 of 'CHAIN_START'."""
        import hashlib

        expected = hashlib.sha256(b"CHAIN_START").hexdigest()
        assert CHAIN_START_SENTINEL == expected
        assert len(CHAIN_START_SENTINEL) == 64
