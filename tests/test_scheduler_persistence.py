from datetime import datetime, timezone
import json
import sqlite3

from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.triggers import EventTrigger, TriggerStore


BASE = datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)


def make_job(name="test-job", status="pending"):
    job = ScheduledJob(
        name=name,
        task=f"task:{name}",
        run_at=BASE.isoformat(),
    )
    job.status = status
    return job


def test_jobs_persist_across_store_instances(tmp_path):
    path = tmp_path / "jobs.db"
    first = SchedulerStore(path)
    job = make_job()
    first.save_job(job)

    second = SchedulerStore(path)
    loaded = second.get_job(job.job_id)

    assert loaded is not None
    assert loaded.to_dict() == job.to_dict()


def test_job_state_persists_across_instances(tmp_path):
    path = tmp_path / "jobs.db"
    first = SchedulerStore(path)
    job = make_job(status="paused")
    first.save_job(job)

    second = SchedulerStore(path)
    assert second.get_job(job.job_id).status == "paused"


def test_running_job_recovered_as_failed(tmp_path):
    path = tmp_path / "jobs.db"
    store = SchedulerStore(path)
    job = make_job(status="running")
    store.save_job(job)

    recovered = store.recover_interrupted_jobs(BASE)

    assert len(recovered) == 1
    loaded = store.get_job(job.job_id)
    assert loaded.status == "failed"
    assert "manual recovery required" in loaded.last_error.lower()


def test_recovery_does_not_reset_pending_jobs(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    pending = make_job(status="pending")
    store.save_job(pending)

    assert store.recover_interrupted_jobs(BASE) == []
    assert store.get_job(pending.job_id).status == "pending"


def test_recovery_does_not_modify_completed_jobs(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    completed = make_job(status="completed")
    store.save_job(completed)

    assert store.recover_interrupted_jobs(BASE) == []
    assert store.get_job(completed.job_id).status == "completed"


def test_recovery_does_not_modify_cancelled_jobs(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    cancelled = make_job(status="cancelled")
    store.save_job(cancelled)

    assert store.recover_interrupted_jobs(BASE) == []
    assert store.get_job(cancelled.job_id).status == "cancelled"


def test_recovery_handles_multiple_interrupted_jobs(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    jobs = [make_job(f"job-{i}", status="running") for i in range(4)]
    for job in jobs:
        store.save_job(job)

    recovered = store.recover_interrupted_jobs(BASE)

    assert len(recovered) == 4
    assert all(store.get_job(job.job_id).status == "failed" for job in jobs)


def test_recovery_is_idempotent(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    job = make_job(status="running")
    store.save_job(job)

    first = store.recover_interrupted_jobs(BASE)
    second = store.recover_interrupted_jobs(BASE)

    assert len(first) == 1
    assert second == []
    assert store.get_job(job.job_id).status == "failed"


def test_recovery_records_timestamp(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    job = make_job(status="running")
    store.save_job(job)

    store.recover_interrupted_jobs(BASE)
    loaded = store.get_job(job.job_id)

    assert loaded.updated_at == BASE.isoformat()


def test_trigger_persistence_across_store_instances(tmp_path):
    path = tmp_path / "triggers.db"
    first = TriggerStore(path)
    trigger = EventTrigger(
        name="test-trigger",
        event_name="test.event",
        job_template={"name": "triggered", "task": "task:triggered"},
    )
    first.save_trigger(trigger)

    second = TriggerStore(path)
    loaded = second.get_trigger(trigger.trigger_id)

    assert loaded is not None
    assert loaded.to_dict() == trigger.to_dict()


def test_processed_event_dedup_persists_across_instances(tmp_path):
    path = tmp_path / "triggers.db"
    first = TriggerStore(path)
    trigger = EventTrigger(
        name="test-trigger",
        event_name="test.event",
        job_template={"name": "triggered", "task": "task:triggered"},
    )
    first.save_trigger(trigger)

    assert first.claim_event(trigger.trigger_id, "event-123") is True

    second = TriggerStore(path)
    assert second.event_was_processed(trigger.trigger_id, "event-123")
    assert second.claim_event(trigger.trigger_id, "event-123") is False


def test_trigger_removal_persists_across_instances(tmp_path):
    path = tmp_path / "triggers.db"
    first = TriggerStore(path)
    trigger = EventTrigger(
        name="test-trigger",
        event_name="test.event",
        job_template={"name": "triggered", "task": "task:triggered"},
    )
    first.save_trigger(trigger)
    first.delete_trigger(trigger.trigger_id)

    second = TriggerStore(path)
    assert second.get_trigger(trigger.trigger_id) is None
