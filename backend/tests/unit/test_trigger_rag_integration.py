"""Unit tests for the ``trigger_rag_ingestion`` Celery task edge cases.

Covers skip/dispatch/failure paths with mocked DB and enqueue dependencies.

Note: ``trigger_rag_ingestion`` is a ``bind=True`` Celery task, so calling
``trigger_rag_ingestion(load_result)`` automatically injects ``self`` as the
task instance. We do NOT pass a mock_task as the first argument — that would
shift the argument positions and test the wrong codepath.
"""

from __future__ import annotations

from unittest.mock import ANY, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from database import connection as db_connection


@pytest.fixture
def sqlite_session(monkeypatch):
    """In-memory SQLite for audit log recording."""
    engine = create_engine("sqlite:///:memory:")
    db_connection.Base.metadata.create_all(engine)
    test_session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(db_connection, "SessionLocal", test_session_factory)

    import src.queue.etl_tasks as etl_tasks_mod

    monkeypatch.setattr(etl_tasks_mod, "SessionLocal", test_session_factory)
    return test_session_factory


@pytest.mark.unit
class TestTriggerRAGIngestion:
    """Edge cases for the trigger_rag_ingestion task."""

    def test_trigger_skips_on_missing_search_id(self, sqlite_session, monkeypatch):
        """No search_id → skip without audit row."""
        from src.queue.etl_tasks import trigger_rag_ingestion

        monkeypatch.setattr("src.queue.etl_tasks._get_publisher", lambda: None)

        result = trigger_rag_ingestion(
            {
                "inquiry_id": 1,
                "rag_scraps": [{"id": "s1", "text": "t"}],
            }
        )

        assert result["rag_ingestion"]["status"] == "skipped"
        assert result["rag_ingestion"]["reason"] == "missing_search_id"

    def test_trigger_skips_on_missing_inquiry_id(self, sqlite_session, monkeypatch):
        """No inquiry_id → skip with audit row."""
        from src.queue.etl_tasks import trigger_rag_ingestion

        monkeypatch.setattr("src.queue.etl_tasks._get_publisher", lambda: None)

        result = trigger_rag_ingestion(
            {
                "search_id": 1,
                "rag_scraps": [{"id": "s1", "text": "t"}],
            }
        )

        assert result["rag_ingestion"]["status"] == "skipped"
        assert result["rag_ingestion"]["reason"] == "missing_inquiry_id"

    def test_trigger_skips_on_empty_rag_scraps(self, sqlite_session, monkeypatch):
        """Empty rag_scraps → skip without dispatching."""
        from src.queue.etl_tasks import trigger_rag_ingestion

        monkeypatch.setattr("src.queue.etl_tasks._get_publisher", lambda: None)

        result = trigger_rag_ingestion(
            {
                "search_id": 1,
                "inquiry_id": 1,
                "rag_scraps": [],
            }
        )

        assert result["rag_ingestion"]["status"] == "skipped"
        assert result["rag_ingestion"]["reason"] == "empty_rag_scraps"
        assert result["rag_scrap_count"] == 0

    def test_trigger_skips_in_eager_mode(self, sqlite_session, monkeypatch):
        """Celery eager mode → skip with 'celery_eager_mode' reason."""
        from src.core.celery_app import app as celery_app
        from src.queue.etl_tasks import trigger_rag_ingestion

        monkeypatch.setattr("src.queue.etl_tasks._get_publisher", lambda: None)
        # Ensure we're in eager mode (default for tests), and RAG_AUTO_INGESTION_EAGER is NOT set
        monkeypatch.delenv("RAG_AUTO_INGESTION_EAGER", raising=False)
        prev_eager = celery_app.conf.task_always_eager
        celery_app.conf.task_always_eager = True

        try:
            result = trigger_rag_ingestion(
                {
                    "search_id": 1,
                    "inquiry_id": 1,
                    "rag_scraps": [{"id": "s1", "text": "t"}],
                }
            )

            assert result["rag_ingestion"]["status"] == "skipped"
            assert result["rag_ingestion"]["reason"] == "celery_eager_mode"
            assert result["rag_scrap_count"] == 1
        finally:
            celery_app.conf.task_always_eager = prev_eager

    def test_trigger_dispatches_and_records_audit(self, sqlite_session, monkeypatch):
        """Successful dispatch → status 'dispatched' with job_id + audit row."""
        from database.models import AuditLog
        from src.core.celery_app import app as celery_app
        from src.queue.etl_tasks import trigger_rag_ingestion

        monkeypatch.setattr("src.queue.etl_tasks._get_publisher", lambda: None)
        # Disable eager mode so the dispatch path fires
        prev_eager = celery_app.conf.task_always_eager
        celery_app.conf.task_always_eager = False

        dispatched = []

        class _AsyncResult:
            id = "rag-job-42"

        def _fake_enqueue(*, alvo_id, scraps, inquiry_id, search_id):
            dispatched.append(
                {
                    "alvo_id": alvo_id,
                    "scraps": scraps,
                    "inquiry_id": inquiry_id,
                    "search_id": search_id,
                }
            )
            return _AsyncResult()

        monkeypatch.setattr("src.queue.etl_tasks._enqueue_rag_ingestion", _fake_enqueue)

        logger_mock = MagicMock()
        monkeypatch.setattr("src.queue.etl_tasks.logger", logger_mock)

        try:
            result = trigger_rag_ingestion(
                {
                    "search_id": 10,
                    "inquiry_id": 5,
                    "rag_scraps": [{"id": "s1", "text": "Ana Silva"}],
                    "rag_alvo_id": "search_10",
                }
            )

            assert result["rag_ingestion"]["status"] == "dispatched"
            assert result["rag_ingestion"]["job_id"] == "rag-job-42"
            assert result["rag_scrap_count"] == 1
            assert len(dispatched) == 1
            assert dispatched[0]["alvo_id"] == "search_10"
            assert dispatched[0]["inquiry_id"] == "5"
            assert dispatched[0]["search_id"] == 10

            # Verify telemetry log for payload size
            logger_mock.info.assert_any_call(
                "dispatching_rag_ingestion",
                search_id=10,
                scrap_count=1,
                payload_size_bytes=ANY,
            )

            # Verify audit row
            session = sqlite_session()
            try:
                audit = session.query(AuditLog).filter(AuditLog.action == "rag.ingestion_dispatched").one()
                assert audit.entity_id == "10"
                assert audit.payload["job_id"] == "rag-job-42"
            finally:
                session.close()
        finally:
            celery_app.conf.task_always_eager = prev_eager

    def test_trigger_handles_dispatch_failure_gracefully(self, sqlite_session, monkeypatch):
        """Dispatch raises → status 'failed_to_dispatch' with error."""
        from src.core.celery_app import app as celery_app
        from src.queue.etl_tasks import trigger_rag_ingestion

        monkeypatch.setattr("src.queue.etl_tasks._get_publisher", lambda: None)
        prev_eager = celery_app.conf.task_always_eager
        celery_app.conf.task_always_eager = False

        def _broken_enqueue(**kwargs):
            raise ConnectionError("Qdrant unreachable")

        monkeypatch.setattr("src.queue.etl_tasks._enqueue_rag_ingestion", _broken_enqueue)

        try:
            result = trigger_rag_ingestion(
                {
                    "search_id": 1,
                    "inquiry_id": 1,
                    "rag_scraps": [{"id": "s1", "text": "t"}],
                }
            )

            assert result["rag_ingestion"]["status"] == "failed_to_dispatch"
            assert "Qdrant unreachable" in result["rag_ingestion"]["error"]
        finally:
            celery_app.conf.task_always_eager = prev_eager

    def test_trigger_output_excludes_raw_rag_scraps(self, sqlite_session, monkeypatch):
        """Output dict must not leak rag_scraps (potentially large payload)."""
        from src.core.celery_app import app as celery_app
        from src.queue.etl_tasks import trigger_rag_ingestion

        monkeypatch.setattr("src.queue.etl_tasks._get_publisher", lambda: None)
        monkeypatch.delenv("RAG_AUTO_INGESTION_EAGER", raising=False)
        prev_eager = celery_app.conf.task_always_eager
        celery_app.conf.task_always_eager = True

        try:
            result = trigger_rag_ingestion(
                {
                    "search_id": 1,
                    "inquiry_id": 1,
                    "rag_scraps": [{"id": "s1", "text": "big payload" * 100}],
                    "evidence_ids": [1, 2],
                    "person_ids": [3],
                }
            )

            assert "rag_scraps" not in result
            assert "rag_scrap_count" in result
            assert result["rag_scrap_count"] == 1
            # Other load_result keys are preserved
            assert result["evidence_ids"] == [1, 2]
            assert result["person_ids"] == [3]
        finally:
            celery_app.conf.task_always_eager = prev_eager
