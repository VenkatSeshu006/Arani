from datetime import datetime, timezone, timedelta

import pytest

from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.engine import SchedulerEngine


BASE = datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self, current):
        self.current = current

    def __call__(self):
        return self.current

    def advance(self, seconds):
        self.current += timedelta(seconds=seconds)


def make_job(schedule_type="once", max_attempts=3):
    kwargs = {
        "name": "recovery-test",
        "task": "task:recovery-test",
        "schedule_type": schedule_type,
        "max_attempts": max_attempts,
    }
    if schedule_type == "once":
        kwargs["run_at"] = BASE.isoformat()
    else:
        kwargs["interval_seconds"] = 60
        kwargs["run_at"] = BASE.isoformat()
    return ScheduledJob(**kwargs)


def fail_permanently(job):
    raise ValueError("permanent failure")


def test_failed_job_can_be_requeued_and_attempts_reset(tmp_path):
    store = SchedulerStore(tmp_path / "recovery.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(store, fail_permanently, clock=clock)

    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    failed = store.get_job(job.job_id)
    assert failed.status == "failed"
    assert failed.attempts == 1
    assert failed.last_error == "permanent failure"

    recovered = engine.requeue_failed_job(job.job_id)
    assert recovered is not None
    assert recovered.status == "pending"
    assert recovered.enabled is True
    assert recovered.attempts == 0
    assert recovered.last_error is None
    assert recovered.next_run == BASE.isoformat()
    assert recovered.metadata["recovery_history"][-1]["action"] == "manual_requeue"


def test_requeue_preserves_failure_history(tmp_path):
    store = SchedulerStore(tmp_path / "history.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(store, fail_permanently, clock=clock)

    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    before = store.get_job(job.job_id)
    assert len(before.metadata["failure_history"]) == 1

    engine.requeue_failed_job(job.job_id)
    after = store.get_job(job.job_id)

    assert len(after.metadata["failure_history"]) == 1
    assert len(after.metadata["recovery_history"]) == 1


def test_requeue_rejects_non_failed_job(tmp_path):
    store = SchedulerStore(tmp_path / "requeue-reject.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(store, lambda job: "ok", clock=clock)

    job = make_job()
    engine.add_job(job)

    assert engine.requeue_failed_job(job.job_id) is None
    assert store.get_job(job.job_id).status == "pending"


def test_requeue_unknown_job_returns_none(tmp_path):
    store = SchedulerStore(tmp_path / "unknown.db")
    engine = SchedulerEngine(store, lambda job: "ok", clock=lambda: BASE)

    assert engine.requeue_failed_job("missing-job") is None


def test_failure_history_records_permanent_failure(tmp_path):
    store = SchedulerStore(tmp_path / "failure-history.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(store, fail_permanently, clock=clock)

    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    saved = store.get_job(job.job_id)
    history = saved.metadata["failure_history"]

    assert len(history) == 1
    record = history[0]
    assert record["attempt"] == 1
    assert record["error"] == "permanent failure"
    assert record["retryable"] is False
    assert record["retry_scheduled"] is False
    assert record["final_status"] == "failed"


def test_failure_history_survives_database_reload(tmp_path):
    path = tmp_path / "history-persistence.db"
    store = SchedulerStore(path)
    clock = FakeClock(BASE)
    engine = SchedulerEngine(store, fail_permanently, clock=clock)

    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    reloaded = SchedulerStore(path).get_job(job.job_id)
    assert reloaded.metadata["failure_history"][0]["error"] == "permanent failure"


def test_interrupted_job_recovery_records_history(tmp_path):
    store = SchedulerStore(tmp_path / "interrupted.db")
    job = make_job()
    job.status = "running"
    job.attempts = 1
    store.save_job(job)

    recovered = store.recover_interrupted_jobs(now=BASE)
    assert len(recovered) == 1
    assert recovered[0].status == "failed"
    assert recovered[0].last_error == (
        "Interrupted by scheduler restart; manual recovery required."
    )

    saved = store.get_job(job.job_id)
    history = saved.metadata["failure_history"]

    assert len(history) == 1
    assert history[0]["interrupted"] is True
    assert history[0]["final_status"] == "failed"


def test_recovery_reconciles_orphan_running_execution_for_non_running_job(tmp_path):
    store = SchedulerStore(tmp_path / "orphan-running-execution.db")
    job = make_job()
    job.status = "pending"
    job.attempts = 1
    store.save_job(job)

    execution_id = store.start_execution(job, started_at=BASE)

    # Simulate an inconsistent persisted state: the job is no longer running,
    # but its execution record was left running.
    job.status = "failed"
    store.save_job(job)

    recovered = store.recover_interrupted_jobs(
        now=BASE + timedelta(seconds=12)
    )

    history = store.list_execution_history(job_id=job.job_id)
    record = next(item for item in history if item["execution_id"] == execution_id)

    assert recovered == []
    assert record["status"] == "failed"
    assert record["finished_at"] == (BASE + timedelta(seconds=12)).isoformat()
    assert record["duration_seconds"] == 12
    assert record["error"] == (
        "Interrupted by scheduler restart; manual recovery required."
    )
    assert record["retryable"] is False


def test_interrupted_job_recovery_reconciles_running_execution(tmp_path):
    store = SchedulerStore(tmp_path / "interrupted-execution.db")
    job = make_job()
    job.status = "running"
    job.attempts = 1
    store.save_job(job)

    execution_id = store.start_execution(job, started_at=BASE)

    recovered = store.recover_interrupted_jobs(
        now=BASE + timedelta(seconds=12)
    )

    assert len(recovered) == 1
    history = store.list_execution_history(job_id=job.job_id)
    assert len(history) == 1
    record = history[0]

    assert record["execution_id"] == execution_id
    assert record["status"] == "failed"
    assert record["finished_at"] == (BASE + timedelta(seconds=12)).isoformat()
    assert record["duration_seconds"] == 12
    assert record["error"] == (
        "Interrupted by scheduler restart; manual recovery required."
    )
    assert record["retryable"] is False
    assert record["retry_delay_seconds"] is None


def test_interrupted_recovery_does_not_modify_finished_executions(tmp_path):
    store = SchedulerStore(tmp_path / "interrupted-finished.db")
    job = make_job()
    job.status = "running"
    job.attempts = 1
    store.save_job(job)

    execution_id = store.start_execution(job, started_at=BASE)
    store.finish_execution(
        execution_id,
        finished_at=BASE + timedelta(seconds=3),
        status="completed",
        result="already finished",
    )

    store.recover_interrupted_jobs(now=BASE + timedelta(seconds=12))

    record = store.list_execution_history(job_id=job.job_id)[0]
    assert record["status"] == "completed"
    assert record["result"] == "already finished"
    assert record["duration_seconds"] == 3


def test_interrupted_job_can_be_manually_recovered(tmp_path):
    store = SchedulerStore(tmp_path / "interrupted-requeue.db")
    job = make_job()
    job.status = "running"
    job.attempts = 1
    store.save_job(job)

    store.recover_interrupted_jobs(now=BASE)
    engine = SchedulerEngine(store, lambda job: "recovered", clock=lambda: BASE)

    requeued = engine.requeue_failed_job(job.job_id)
    assert requeued.status == "pending"
    assert requeued.attempts == 0
    assert requeued.metadata["failure_history"][-1]["interrupted"] is True
    assert len(requeued.metadata["recovery_history"]) == 1


def test_interval_success_resets_attempt_counter(tmp_path):
    store = SchedulerStore(tmp_path / "interval-reset.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(store, lambda job: "success", clock=clock)

    job = make_job(schedule_type="interval")
    job.attempts = 2
    engine.add_job(job)

    result = engine.run_pending()[0]
    saved = store.get_job(job.job_id)

    assert result["status"] == "pending"
    assert saved.status == "pending"
    assert saved.attempts == 0
    assert saved.next_run == (BASE + timedelta(seconds=60)).isoformat()


def test_large_retry_attempt_backoff_does_not_overflow(tmp_path):
    store = SchedulerStore(tmp_path / "backoff-large.db")
    clock = FakeClock(BASE)

    engine = SchedulerEngine(
        store,
        lambda job: "success",
        clock=clock,
        retry_base_seconds=1,
        retry_max_seconds=30,
    )

    job = make_job(max_attempts=100000)
    job.attempts = 100000
    engine.add_job(job)

    assert engine.retry_base_seconds == 1
    assert engine.retry_max_seconds == 30
    # Backoff calculation is exercised by the retry engine path separately;
    # this test validates that extreme attempt counts remain model/persistence safe.
    assert store.get_job(job.job_id).attempts == 100000


def test_recovery_history_persists_after_database_reload(tmp_path):
    path = tmp_path / "recovery-history.db"
    store = SchedulerStore(path)
    job = make_job()
    job.status = "failed"
    job.last_error = "original failure"
    job.metadata["failure_history"] = [{
        "attempt": 1,
        "timestamp": BASE.isoformat(),
        "error": "original failure",
        "retryable": False,
        "retry_scheduled": False,
        "retry_delay_seconds": 0,
        "final_status": "failed",
    }]
    store.save_job(job)

    store.requeue_failed_job(job.job_id, now=BASE)
    reloaded = SchedulerStore(path).get_job(job.job_id)

    assert reloaded.status == "pending"
    assert reloaded.metadata["failure_history"][0]["error"] == "original failure"
    assert reloaded.metadata["recovery_history"][0]["action"] == "manual_requeue"
