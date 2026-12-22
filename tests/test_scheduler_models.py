"""Arani Scheduler Model Tests."""

import pytest
from datetime import datetime, timezone

from core.scheduler.models import ScheduledJob, VALID_STATUSES


FUTURE = "2030-01-01T10:00:00+00:00"


def test_create_once_job():
    job = ScheduledJob(
        name="Backup",
        task="Run backup task",
        run_at=FUTURE,
    )
    assert job.schedule_type == "once"
    assert job.status == "pending"
    assert job.enabled is True
    assert job.attempts == 0
    assert job.max_attempts == 3
    assert job.job_id


def test_create_interval_job():
    job = ScheduledJob(
        name="Recurring",
        task="Recurring task",
        schedule_type="interval",
        interval_seconds=60,
    )
    assert job.interval_seconds == 60
    assert job.run_at is None


def test_job_id_is_unique():
    a = ScheduledJob(name="A", task="Task A", run_at=FUTURE)
    b = ScheduledJob(name="B", task="Task B", run_at=FUTURE)
    assert a.job_id != b.job_id


def test_empty_name_rejected():
    with pytest.raises(ValueError, match="name"):
        ScheduledJob(name="", task="Task", run_at=FUTURE)


def test_empty_task_rejected():
    with pytest.raises(ValueError, match="task"):
        ScheduledJob(name="Job", task="", run_at=FUTURE)


def test_invalid_schedule_type_rejected():
    with pytest.raises(ValueError, match="schedule_type"):
        ScheduledJob(name="Job", task="Task", schedule_type="invalid_type")


def test_cron_schedule_type_validated():
    job = ScheduledJob(name="Weekly", task="Run report", schedule_type="cron", cron_expression="0 9 * * 1")
    assert job.cron_expression == "0 9 * * 1"
    with pytest.raises(ValueError, match="Invalid cron_expression"):
        ScheduledJob(name="BadCron", task="Run report", schedule_type="cron", cron_expression="not a cron")


def test_once_requires_run_at():
    with pytest.raises(ValueError, match="run_at"):
        ScheduledJob(name="Job", task="Task")


def test_once_rejects_interval():
    with pytest.raises(ValueError, match="interval_seconds"):
        ScheduledJob(
            name="Job",
            task="Task",
            run_at=FUTURE,
            interval_seconds=60,
        )


def test_interval_requires_positive_interval():
    with pytest.raises(ValueError, match="interval_seconds"):
        ScheduledJob(
            name="Job",
            task="Task",
            schedule_type="interval",
            interval_seconds=0,
        )


def test_naive_datetime_rejected():
    with pytest.raises(ValueError, match="timezone"):
        ScheduledJob(
            name="Job",
            task="Task",
            run_at="2030-01-01T10:00:00",
        )


def test_invalid_status_rejected():
    with pytest.raises(ValueError, match="status"):
        ScheduledJob(
            name="Job",
            task="Task",
            run_at=FUTURE,
            status="unknown",
        )


def test_attempts_validation():
    with pytest.raises(ValueError, match="attempts"):
        ScheduledJob(
            name="Job",
            task="Task",
            run_at=FUTURE,
            attempts=-1,
        )


def test_metadata_validation():
    with pytest.raises(ValueError, match="metadata"):
        ScheduledJob(
            name="Job",
            task="Task",
            run_at=FUTURE,
            metadata="invalid",
        )


def test_serialization_roundtrip():
    original = ScheduledJob(
        name="Serialization",
        task="Test serialization",
        run_at=FUTURE,
        metadata={"source": "test", "priority": 2},
    )

    restored = ScheduledJob.from_dict(original.to_dict())

    assert restored.to_dict() == original.to_dict()


def test_from_dict_ignores_unknown_fields():
    data = {
        "name": "Job",
        "task": "Task",
        "run_at": FUTURE,
        "unknown_field": "ignored",
    }
    job = ScheduledJob.from_dict(data)
    assert job.name == "Job"
    assert not hasattr(job, "unknown_field")


def test_status_update():
    job = ScheduledJob(name="Job", task="Task", run_at=FUTURE)
    previous = job.updated_at

    job.update_status("running")

    assert job.status == "running"
    assert job.updated_at >= previous


def test_invalid_status_update():
    job = ScheduledJob(name="Job", task="Task", run_at=FUTURE)
    with pytest.raises(ValueError):
        job.update_status("invalid")


def test_enable_disable():
    job = ScheduledJob(name="Job", task="Task", run_at=FUTURE)

    job.disable()
    assert job.enabled is False

    job.enable()
    assert job.enabled is True


def test_all_statuses_are_supported():
    job = ScheduledJob(name="Job", task="Task", run_at=FUTURE)
    for status in VALID_STATUSES:
        job.update_status(status)
        assert job.status == status
