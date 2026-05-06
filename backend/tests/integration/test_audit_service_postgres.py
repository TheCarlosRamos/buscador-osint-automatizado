"""Integration tests for the audit-trail service against the live Postgres
schema (issue #75). Exercises the bits SQLite cannot model:

- ``evidence_id`` FK enforcement (insert with bogus FK fails)
- ``get_history_by_evidence`` returns the expected rows
- The append-only trigger from #26-B / #103 still rejects UPDATE / DELETE
  on rows the service wrote — so the no-mutation contract is enforced at
  both the application AND database layers.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import IntegrityError, InternalError, ProgrammingError
from sqlalchemy.orm import Session

from src.audit.service import (
    get_history_by_evidence,
    get_history_by_record,
    get_history_by_user,
    record_audit,
)


def _database_url() -> str | None:
    user = os.getenv("POSTGRES_USER")
    password = os.getenv("POSTGRES_PASSWORD")
    host = os.getenv("POSTGRES_HOST")
    db = os.getenv("POSTGRES_DB")
    port = os.getenv("POSTGRES_PORT", "5432")
    if not all([user, password, host, db]):
        return None
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{db}"


@pytest.fixture
def engine() -> Iterator[Engine]:
    url = _database_url()
    if not url:
        pytest.skip("Postgres env vars not set")
    eng = create_engine(url, future=True)
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"Postgres not reachable: {exc}")
    yield eng
    eng.dispose()


@pytest.fixture
def seeded_evidence(engine: Engine) -> Iterator[int]:
    """Insert a search + evidence row, return the evidence id; clean up using the
    audit_log.allow_writes bypass marker so the #26-B trigger does not reject
    the audit-row deletes our tests inserted."""
    with engine.begin() as conn:
        search_id = conn.execute(
            text(
                """
                INSERT INTO searches (query, status)
                VALUES ('audit-int-test', 'running')
                RETURNING id
                """
            )
        ).scalar_one()
        evidence_id = conn.execute(
            text(
                """
                INSERT INTO evidences (search_id, source, source_url, storage_path, sha256, content_type)
                VALUES (:sid, 'test', 'https://example.com/x', '/tmp/x',
                        'a' || repeat('0', 63), 'text/plain')
                RETURNING id
                """
            ),
            {"sid": search_id},
        ).scalar_one()
    yield evidence_id
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL audit_log.allow_writes = 'on'"))
        conn.execute(text("DELETE FROM audit_logs WHERE evidence_id = :i"), {"i": evidence_id})
        conn.execute(text("DELETE FROM evidences WHERE id = :i"), {"i": evidence_id})
        conn.execute(text("DELETE FROM searches WHERE id = :i"), {"i": search_id})


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    """Fresh Session per test; ``commit()`` is called in-place when the test
    needs to flush — never wrapped in ``with session.begin()`` because the
    session's autobegin-on-demand mode collides with explicit begin blocks."""
    with Session(engine) as s:
        yield s


@pytest.mark.integration
class TestAuditServicePostgres:
    def test_evidence_fk_enforced(self, engine: Engine):
        """Recording with a non-existent evidence_id must fail — that's the
        whole point of the FK column. Use a fresh session inside an
        ``engine.begin()`` block so the failure rolls back cleanly without
        leaving residue for the next test."""
        bogus = 9_999_999
        with pytest.raises((IntegrityError, ProgrammingError)):
            with Session(engine) as s, s.begin():
                record_audit(
                    s,
                    user_id=1,
                    action="VIEW_EVIDENCE",
                    target_table="evidences",
                    target_id=bogus,
                    evidence_id=bogus,
                    ip="127.0.0.1",
                    user_agent="pytest",
                )

    def test_get_history_by_evidence_returns_recorded_rows(
        self, engine: Engine, session: Session, seeded_evidence: int
    ):
        record_audit(
            session,
            user_id=1,
            action="VIEW_EVIDENCE",
            target_table="evidences",
            target_id=seeded_evidence,
            evidence_id=seeded_evidence,
            ip="127.0.0.1",
            user_agent="pytest",
        )
        record_audit(
            session,
            user_id=1,
            action="DOWNLOAD_EVIDENCE",
            target_table="evidences",
            target_id=seeded_evidence,
            evidence_id=seeded_evidence,
            ip="127.0.0.1",
            user_agent="pytest",
        )
        session.commit()

        rows = get_history_by_evidence(session, seeded_evidence)
        actions = {r.action for r in rows}
        assert {"VIEW_EVIDENCE", "DOWNLOAD_EVIDENCE"}.issubset(actions)

    def test_get_history_by_user_and_record_use_indexes(self, engine: Engine, session: Session, seeded_evidence: int):
        record_audit(
            session,
            user_id=42,
            action="LOGIN",
            target_table="users",
            target_id=42,
            ip="127.0.0.1",
            user_agent="pytest",
        )
        record_audit(
            session,
            user_id=42,
            action="VIEW_EVIDENCE",
            target_table="evidences",
            target_id=seeded_evidence,
            evidence_id=seeded_evidence,
            ip="127.0.0.1",
            user_agent="pytest",
        )
        session.commit()

        user_history = get_history_by_user(session, 42)
        assert len(user_history) >= 2
        assert all(r.actor == "user:42" for r in user_history)

        record_history = get_history_by_record(session, "evidences", seeded_evidence)
        assert any(r.action == "VIEW_EVIDENCE" for r in record_history)

    def test_recorded_rows_cannot_be_updated_or_deleted(self, engine: Engine, session: Session, seeded_evidence: int):
        """Defence-in-depth: even if the service exported a mutator, the
        immutability trigger from #26-B / #103 would reject the operation."""
        row = record_audit(
            session,
            user_id=1,
            action="VIEW_EVIDENCE",
            target_table="evidences",
            target_id=seeded_evidence,
            evidence_id=seeded_evidence,
            ip="127.0.0.1",
            user_agent="pytest",
        )
        session.commit()
        row_id = row.id

        with pytest.raises((InternalError, ProgrammingError)) as exc, engine.begin() as conn:
            conn.execute(text("UPDATE audit_logs SET actor = 'tampered' WHERE id = :i"), {"i": row_id})
        assert "append-only" in str(exc.value).lower() or "42501" in str(exc.value)

        with pytest.raises((InternalError, ProgrammingError)) as exc, engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_logs WHERE id = :i"), {"i": row_id})
        assert "append-only" in str(exc.value).lower() or "42501" in str(exc.value)
