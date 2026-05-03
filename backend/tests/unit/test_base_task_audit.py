"""Tests for BaseScraperTask audit-log DB writes (closes the last two ACs of #25)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from celery import Celery

from src.queue.base_task import BaseScraperTask, _record_task_audit


@pytest.fixture
def patched_record_audit():
    """Patch the helper at the import site so we can assert how hooks call it."""
    with patch("src.queue.base_task._record_task_audit") as mock:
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
