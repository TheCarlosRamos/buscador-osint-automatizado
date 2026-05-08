"""Tests for BaseScraperTask audit-log DB writes (closes the last two ACs of #25)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from celery import Celery

from src.queue.base_task import BaseScraperTask, _dispatch_evidence_pipeline, _record_task_audit


@pytest.fixture
def patched_record_audit():
    """Patch the helper at the import site so we can assert how hooks call it.

    The class methods that call ``_record_task_audit`` are defined in
    ``shared.celery.base_task``; patching ``src.queue.base_task._record_task_audit``
    (the shim re-export) would not intercept those calls.
    """
    with patch("shared.celery.base_task._record_task_audit") as mock:
        yield mock


@pytest.fixture
def app_with_task(celery_app: Celery):
    @celery_app.task(base=BaseScraperTask, bind=True, name="audit_test_task")
    def sample_task(self, fail: bool = False):  # noqa: FBT001, FBT002
        if fail:
            raise ValueError("boom")
        return {"ok": True}

    return celery_app, sample_task


@pytest.mark.unit
class TestRecordTaskAuditHelper:
    """Drive the helper directly to prove it inserts via the audit service."""

    def test_calls_record_audit_with_celery_actor_format(self):
        fake_session = MagicMock()
        with (
            patch("database.connection.SessionLocal", return_value=fake_session) as session_local,
            patch("src.audit.service.record_audit") as record_audit,
        ):
            fake_session.__enter__.return_value = fake_session
            fake_session.__exit__.return_value = False

            _record_task_audit(
                task_name="src.queue.tasks.health_check_scrapers",
                task_id="abc-123",
                action="task.started",
                details={"args": "()", "kwargs": "{}", "proxy_configured": False},
            )

            session_local.assert_called_once()
            record_audit.assert_called_once()
            call = record_audit.call_args
            assert call.kwargs["actor"] == "system:celery:src.queue.tasks.health_check_scrapers"
            assert call.kwargs["action"] == "task.started"
            assert call.kwargs["target_table"] == "celery_task"
            assert call.kwargs["target_id"] is None
            assert call.kwargs["ip"] is None
            assert call.kwargs["user_agent"] is None
            assert call.kwargs["details"]["task_id"] == "abc-123"
            assert call.kwargs["details"]["args"] == "()"
            fake_session.commit.assert_called_once()

    def test_truncates_actor_to_column_width(self):
        """audit_logs.actor is VARCHAR(128) — a long task name must not blow up the INSERT."""
        long_name = "src.queue.scrapers." + ("x" * 200)
        fake_session = MagicMock()
        with (
            patch("database.connection.SessionLocal", return_value=fake_session),
            patch("src.audit.service.record_audit") as record_audit,
        ):
            fake_session.__enter__.return_value = fake_session
            fake_session.__exit__.return_value = False

            _record_task_audit(task_name=long_name, task_id="t1", action="task.started", details={})

            actor = record_audit.call_args.kwargs["actor"]
            assert len(actor) <= 128
            assert actor.startswith("system:celery:")

    def test_swallows_db_errors_so_worker_does_not_crash(self, caplog):
        """A DB outage during audit write must not propagate — task must keep running."""
        with patch("database.connection.SessionLocal", side_effect=RuntimeError("db is down")):
            # Must not raise.
            _record_task_audit(
                task_name="some.task",
                task_id="t1",
                action="task.started",
                details={},
            )
        # No assertion on log content here — structlog's default config doesn't
        # route through caplog; the contract we care about is "does not raise".


@pytest.mark.unit
class TestBaseScraperTaskHooksCallAudit:
    """End-to-end: run an eager task and prove each hook fires _record_task_audit."""

    def test_successful_run_emits_started_then_completed(self, app_with_task, patched_record_audit):
        _, task = app_with_task
        result = task.apply(args=(False,))
        assert result.status == "SUCCESS"

        actions = [c.kwargs["action"] for c in patched_record_audit.call_args_list]
        assert "task.started" in actions
        assert "task.completed" in actions

        started_call = next(c for c in patched_record_audit.call_args_list if c.kwargs["action"] == "task.started")
        assert started_call.kwargs["task_name"] == "audit_test_task"
        assert "task_id" in started_call.kwargs
        assert "args" in started_call.kwargs["details"]
        assert "kwargs" in started_call.kwargs["details"]
        assert started_call.kwargs["details"]["proxy_configured"] is False

        completed_call = next(c for c in patched_record_audit.call_args_list if c.kwargs["action"] == "task.completed")
        assert completed_call.kwargs["details"]["status"] == "SUCCESS"
        assert "elapsed_seconds" in completed_call.kwargs["details"]

    def test_on_failure_hook_emits_failed_event(self, celery_app: Celery, patched_record_audit):
        """Eager mode doesn't invoke on_failure — drive the hook directly on a bound task."""

        @celery_app.task(base=BaseScraperTask, bind=True, name="direct_failure_task")
        def t(self):  # pragma: no cover
            return None

        task = celery_app.tasks["direct_failure_task"]
        task.push_request(retries=3)
        try:
            task.on_failure(ValueError("boom"), "task-id-1", (), {}, einfo=None)
        finally:
            task.pop_request()

        failed_calls = [c for c in patched_record_audit.call_args_list if c.kwargs["action"] == "task.failed"]
        assert len(failed_calls) == 1
        assert failed_calls[0].kwargs["task_name"] == "direct_failure_task"
        assert failed_calls[0].kwargs["task_id"] == "task-id-1"
        assert failed_calls[0].kwargs["details"]["exception"] == "boom"
        assert failed_calls[0].kwargs["details"]["retries_exhausted"] is True

    def test_on_retry_hook_emits_retry_event(self, celery_app: Celery, patched_record_audit):
        """Eager mode doesn't invoke on_retry — drive the hook directly on a bound task."""

        @celery_app.task(base=BaseScraperTask, bind=True, name="direct_retry_task")
        def t(self):  # pragma: no cover
            return None

        task = celery_app.tasks["direct_retry_task"]
        task.push_request(retries=1)
        try:
            task.on_retry(ValueError("transient"), "task-id-2", (), {}, einfo=None)
        finally:
            task.pop_request()

        retry_calls = [c for c in patched_record_audit.call_args_list if c.kwargs["action"] == "task.retry"]
        assert len(retry_calls) == 1
        assert retry_calls[0].kwargs["details"]["exception"] == "transient"
        assert retry_calls[0].kwargs["details"]["retry_count"] == 1


def _scraper_result_dict(**overrides):
    """Minimal valid ScraperResult.model_dump(mode='json') for hook tests."""
    base = {
        "search_id": 42,
        "inquiry_id": None,
        "source": "test_source",
        "source_url": "https://example.test/profile/123",
        "scraped_at": "2026-05-03T12:00:00+00:00",
        "raw_payload": {"hello": "world"},
        "media": [],
    }
    base.update(overrides)
    return base


@pytest.mark.unit
class TestEvidencePipelineHook:
    """The post-execution hook that dispatches the ETL chain — issue #147."""

    def test_dispatches_run_pipeline_when_retval_is_scraper_result(self, app_with_task, patched_record_audit):
        celery_app, _ = app_with_task

        @celery_app.task(base=BaseScraperTask, bind=True, name="scraper_returning_result")
        def scraper(self):
            return _scraper_result_dict()

        async_result_mock = MagicMock(id="etl-chain-id-1")
        with patch.object(celery_app, "send_task", return_value=async_result_mock) as send_task:
            result = scraper.apply()
            assert result.status == "SUCCESS"

            send_task.assert_called_once()
            assert send_task.call_args.args[0] == "src.queue.etl.run_pipeline"
            assert send_task.call_args.kwargs["queue"] == "etl"
            payload = send_task.call_args.kwargs["args"][0]
            assert payload["search_id"] == 42
            assert payload["source"] == "test_source"

        actions = [c.kwargs["action"] for c in patched_record_audit.call_args_list]
        assert "task.evidence_pipeline_dispatched" in actions
        dispatched = next(
            c for c in patched_record_audit.call_args_list if c.kwargs["action"] == "task.evidence_pipeline_dispatched"
        )
        assert dispatched.kwargs["details"]["etl_chain_id"] == "etl-chain-id-1"
        assert dispatched.kwargs["details"]["source"] == "test_source"

    def test_dispatches_each_scraper_result_when_retval_is_list(self, app_with_task, patched_record_audit):
        celery_app, _ = app_with_task

        @celery_app.task(base=BaseScraperTask, bind=True, name="scraper_returning_result_list")
        def scraper(self):
            return [
                _scraper_result_dict(source="alpha"),
                _scraper_result_dict(source="beta", source_url="https://example.test/beta"),
            ]

        async_result_mock = MagicMock(id="etl-chain-id-list")
        with patch.object(celery_app, "send_task", return_value=async_result_mock) as send_task:
            result = scraper.apply()
            assert result.status == "SUCCESS"

            assert send_task.call_count == 2
            assert [call.kwargs["args"][0]["source"] for call in send_task.call_args_list] == ["alpha", "beta"]

        dispatched = [
            c for c in patched_record_audit.call_args_list if c.kwargs["action"] == "task.evidence_pipeline_dispatched"
        ]
        assert [c.kwargs["details"]["source"] for c in dispatched] == ["alpha", "beta"]

    def test_dispatches_each_scraper_result_when_retval_is_mixed_list(self, app_with_task, patched_record_audit):
        celery_app, _ = app_with_task

        @celery_app.task(base=BaseScraperTask, bind=True, name="scraper_returning_mixed_list")
        def scraper(self):
            return [
                _scraper_result_dict(source="gamma"),
                {"invalid": "shape"},
                _scraper_result_dict(source="delta"),
            ]

        async_result_mock = MagicMock(id="etl-chain-id-mixed")
        with patch.object(celery_app, "send_task", return_value=async_result_mock) as send_task:
            result = scraper.apply()
            assert result.status == "SUCCESS"

            # Only the valid ScraperResult-shaped dicts should be dispatched
            assert send_task.call_count == 2
            assert [call.kwargs["args"][0]["source"] for call in send_task.call_args_list] == ["gamma", "delta"]

        dispatched = [
            c for c in patched_record_audit.call_args_list if c.kwargs["action"] == "task.evidence_pipeline_dispatched"
        ]
        assert [c.kwargs["details"]["source"] for c in dispatched] == ["gamma", "delta"]

    def test_no_dispatch_for_non_scraper_retval(self, app_with_task, patched_record_audit):
        """Non-scraper tasks (health checks, retention purges) must NOT dispatch."""
        celery_app, task = app_with_task  # returns {"ok": True}
        with patch.object(celery_app, "send_task") as send_task:
            result = task.apply(args=(False,))
            assert result.status == "SUCCESS"
            send_task.assert_not_called()

        actions = [c.kwargs["action"] for c in patched_record_audit.call_args_list]
        assert "task.evidence_pipeline_dispatched" not in actions

    def test_dispatch_failure_does_not_crash_task(self, app_with_task, patched_record_audit):
        """If send_task raises, the task still returns SUCCESS — alert via structlog."""
        celery_app, _ = app_with_task

        @celery_app.task(base=BaseScraperTask, bind=True, name="scraper_with_broken_etl")
        def scraper(self):
            return _scraper_result_dict(source="broken_source")

        with patch.object(celery_app, "send_task", side_effect=RuntimeError("etl broker down")):
            result = scraper.apply()
            assert result.status == "SUCCESS"

        actions = [c.kwargs["action"] for c in patched_record_audit.call_args_list]
        assert "task.evidence_pipeline_dispatched" not in actions

    def test_no_dispatch_when_status_not_success(self, celery_app: Celery, patched_record_audit):
        """Drive after_return directly with a FAILURE status — must skip dispatch."""

        @celery_app.task(base=BaseScraperTask, bind=True, name="direct_failure_dispatch_check")
        def t(self):  # pragma: no cover
            return None

        task = celery_app.tasks["direct_failure_dispatch_check"]
        task.push_request(retries=0)
        try:
            with patch.object(celery_app, "send_task") as send_task:
                task.after_return("FAILURE", _scraper_result_dict(), "tid", (), {}, einfo=None)
                send_task.assert_not_called()
        finally:
            task.pop_request()


@pytest.mark.unit
class TestDispatchEvidencePipelineHelper:
    """Drive the helper directly to cover the silent-skip branch."""

    def test_non_scraper_retval_skipped(self):
        """Dicts without the required scraper-result keys must NOT be dispatched."""
        mock_task = MagicMock()
        _dispatch_evidence_pipeline(
            task=mock_task,
            task_name="not_a_scraper",
            task_id="t1",
            retval={"unrelated": "shape"},
        )
        mock_task.app.send_task.assert_not_called()

    def test_unexpected_exception_logs_and_swallows(self):
        """If send_task raises, the helper warns via structlog and returns."""
        mock_task = MagicMock()
        mock_task.app.send_task.side_effect = RuntimeError("broker offline")
        # Must not raise.
        _dispatch_evidence_pipeline(
            task=mock_task,
            task_name="scraper_x",
            task_id="t2",
            retval=_scraper_result_dict(),
        )
