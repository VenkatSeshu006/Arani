from datetime import datetime

import pytest

from core.scheduler.engine import SchedulerEngine
from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from tools.scheduler_tools import SchedulerTools


def make_tools(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    return SchedulerTools(SchedulerEngine(store, executor=lambda job: None))


def test_scheduler_tools_create_list_pause_resume_and_cancel(tmp_path):
    tools = make_tools(tmp_path)
    result = tools.manage_scheduled_task(
        operation="create",
        name="Morning research",
        task="Research the daily AI news",
        action="research",
        run_at="2027-01-01T09:00:00+05:30",
    )
    job_id = result["job_id"]

    assert result["status"] == "pending"
    assert result["schedule_type"] == "once"
    assert tools.engine.store.get_job(job_id).metadata["action"] == "research"
    assert tools.manage_scheduled_task(operation="list")[0]["job_id"] == job_id
    assert tools.manage_scheduled_task(operation="pause", job_id=job_id)["status"] == "paused"
    assert tools.manage_scheduled_task(operation="resume", job_id=job_id)["status"] == "pending"
    assert tools.manage_scheduled_task(operation="cancel", job_id=job_id)["status"] == "cancelled"


def test_scheduler_tools_create_interval_job(tmp_path):
    tools = make_tools(tmp_path)
    result = tools.manage_scheduled_task(
        operation="create",
        name="Periodic check",
        task="Inspect the project status",
        action="inspect",
        schedule_type="interval",
        run_at="2027-01-01T09:00:00+05:30",
        interval_seconds=3600,
    )

    assert result["schedule_type"] == "interval"
    assert datetime.fromisoformat(result["next_run"]).tzinfo is not None


@pytest.mark.parametrize("action", [None, "publish"])
def test_scheduler_task_requires_supported_execution_action(tmp_path, action):
    with pytest.raises(ValueError, match="action must be one of"):
        make_tools(tmp_path).manage_scheduled_task(
            operation="create",
            name="Task",
            task="Perform an unsupported action",
            action=action,
            run_at="2027-01-01T09:00:00Z",
        )


@pytest.mark.parametrize("operation", ["pause", "resume", "cancel"])
def test_scheduler_tools_require_known_job(tmp_path, operation):
    with pytest.raises(ValueError, match="Cannot"):
        make_tools(tmp_path).manage_scheduled_task(operation=operation, job_id="missing")


def test_scheduler_tools_fail_closed_on_unknown_operation(tmp_path):
    with pytest.raises(ValueError, match="operation must be"):
        make_tools(tmp_path).manage_scheduled_task(operation="delete", job_id="any")


def test_scheduler_tools_require_timezone_for_one_shot(tmp_path):
    with pytest.raises(ValueError, match="timezone information"):
        make_tools(tmp_path).manage_scheduled_task(
            operation="create",
            name="Invalid time",
            task="Do a task",
            action="implementation",
            run_at="2027-01-01T09:00:00",
        )


def test_scheduler_tools_require_first_run_time_for_interval(tmp_path):
    with pytest.raises(ValueError, match="first execution"):
        make_tools(tmp_path).manage_scheduled_task(
            operation="create",
            name="Periodic check",
            task="Inspect the project status",
            action="inspect",
            schedule_type="interval",
            interval_seconds=3600,
        )


def test_scheduler_tools_reject_past_first_run_time(tmp_path):
    with pytest.raises(ValueError, match="must be in the future"):
        make_tools(tmp_path).manage_scheduled_task(
            operation="create",
            name="Expired task",
            task="Inspect the project status",
            action="inspect",
            run_at="2000-01-01T09:00:00Z",
        )


def test_scheduler_tools_retry_only_requeues_failed_job(tmp_path):
    tools = make_tools(tmp_path)
    job = ScheduledJob(
        name="Failed research",
        task="Research the daily AI news",
        schedule_type="once",
        run_at="2027-01-01T09:00:00Z",
        metadata={"action": "research"},
        status="failed",
        attempts=2,
        last_error="Local model was unavailable",
    )
    tools.engine.store.save_job(job)

    result = tools.manage_scheduled_task(operation="retry", job_id=job.job_id)
    recovered = tools.engine.store.get_job(job.job_id)

    assert result["status"] == "pending"
    assert datetime.fromisoformat(result["next_run"]) <= datetime.now().astimezone()
    assert recovered.attempts == 0
    assert recovered.last_error is None
    assert recovered.metadata["recovery_history"][-1]["action"] == "manual_requeue"


def test_scheduler_tools_retry_rejects_pending_and_unknown_jobs(tmp_path):
    tools = make_tools(tmp_path)
    pending = tools.manage_scheduled_task(
        operation="create",
        name="Future task",
        task="Inspect the project",
        action="inspect",
        run_at="2027-01-01T09:00:00Z",
    )

    with pytest.raises(ValueError, match="only failed jobs"):
        tools.manage_scheduled_task(operation="retry", job_id=pending["job_id"])
    with pytest.raises(ValueError, match="only failed jobs"):
        tools.manage_scheduled_task(operation="retry", job_id="unknown")
