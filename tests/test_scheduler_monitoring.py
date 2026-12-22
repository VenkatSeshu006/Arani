from datetime import datetime, timezone, timedelta

from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.engine import SchedulerEngine, RetryableTaskError
from core.scheduler.worker import SchedulerWorker


BASE = datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)


def make_job():
    return ScheduledJob(
        name="monitoring-test",
        task="task:monitoring-test",
        run_at=BASE.isoformat(),
    )


def test_execution_history_records_success(tmp_path):
    store = SchedulerStore(tmp_path / "monitor.db")
    engine = SchedulerEngine(store, lambda job: "success-result", clock=lambda: BASE)
    job = make_job()
    engine.add_job(job)

    outcome = engine.run_pending()[0]
    history = store.list_execution_history(job_id=job.job_id)

    assert outcome["status"] == "completed"
    assert len(history) == 1
    assert history[0]["status"] == "completed"
    assert history[0]["result"] == "success-result"
    assert history[0]["error"] is None
    assert history[0]["started_at"] is not None
    assert history[0]["finished_at"] is not None
    assert history[0]["duration_seconds"] >= 0


def test_execution_history_records_permanent_failure(tmp_path):
    store = SchedulerStore(tmp_path / "monitor-fail.db")

    def fail(job):
        raise ValueError("execution error")

    engine = SchedulerEngine(store, fail, clock=lambda: BASE)
    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    history = store.list_execution_history(job_id=job.job_id)
    assert history[0]["status"] == "failed"
    assert history[0]["error"] == "execution error"
    assert history[0]["retryable"] is False


def test_execution_history_records_retry(tmp_path):
    store = SchedulerStore(tmp_path / "monitor-retry.db")

    def retry(job):
        raise RetryableTaskError("temporary issue")

    engine = SchedulerEngine(store, retry, clock=lambda: BASE)
    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    history = store.list_execution_history(job_id=job.job_id)
    assert history[0]["status"] == "retrying"
    assert history[0]["error"] == "temporary issue"
    assert history[0]["retryable"] is True
    assert history[0]["retry_delay_seconds"] == 5


def test_execution_history_filters_by_status_and_job(tmp_path):
    store = SchedulerStore(tmp_path / "monitor-filter.db")
    engine = SchedulerEngine(store, lambda job: "ok", clock=lambda: BASE)

    first = make_job()
    second = make_job()
    engine.add_job(first)
    engine.add_job(second)
    engine.run_pending()

    assert len(store.list_execution_history(job_id=first.job_id)) == 1
    assert len(store.list_execution_history(status="completed")) == 2
    assert len(store.list_execution_history(status="failed")) == 0
    assert len(store.list_execution_history(limit=1)) == 1


def test_execution_history_rejects_naive_datetime_filters(tmp_path):
    import pytest

    store = SchedulerStore(tmp_path / "monitor-naive-time.db")
    naive = datetime(2030, 1, 1, 10, 0)

    with pytest.raises(ValueError, match="timezone"):
        store.list_execution_history(since=naive)


def test_execution_history_returns_empty_for_nonpositive_limits(tmp_path):
    store = SchedulerStore(tmp_path / "monitor-limit.db")

    assert store.list_execution_history(limit=0) == []
    assert store.list_execution_history(limit=-1) == []


def test_execution_history_persists_across_store_instances(tmp_path):
    path = tmp_path / "monitor-persistence.db"
    store = SchedulerStore(path)
    engine = SchedulerEngine(store, lambda job: "persisted", clock=lambda: BASE)
    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    reloaded = SchedulerStore(path)
    history = reloaded.list_execution_history(job_id=job.job_id)
    assert len(history) == 1
    assert history[0]["result"] == "persisted"


def test_monitoring_summary_counts_jobs_and_executions(tmp_path):
    store = SchedulerStore(tmp_path / "monitor-summary.db")
    engine = SchedulerEngine(store, lambda job: "ok", clock=lambda: BASE)

    completed = make_job()
    pending = ScheduledJob(
        name="future-job",
        task="task:future",
        run_at=(BASE + timedelta(days=1)).isoformat(),
    )
    engine.add_job(completed)
    engine.add_job(pending)
    engine.run_pending()

    summary = store.get_monitoring_summary()
    assert summary["total_jobs"] == 2
    assert summary["job_counts"]["completed"] == 1
    assert summary["job_counts"]["pending"] == 1
    assert summary["total_executions"] == 1
    assert summary["execution_counts"]["completed"] == 1


def test_monitoring_summary_aggregates_execution_counts_without_loading_history(tmp_path, monkeypatch):
    store = SchedulerStore(tmp_path / "monitor-aggregate.db")
    engine = SchedulerEngine(store, lambda job: "ok", clock=lambda: BASE)

    first = make_job()
    second = make_job()
    engine.add_job(first)
    engine.add_job(second)
    engine.run_pending()

    def fail_history_loading(*args, **kwargs):
        raise AssertionError("Monitoring summary should not load execution history records")

    monkeypatch.setattr(store, "list_execution_history", fail_history_loading)

    summary = store.get_monitoring_summary()

    assert summary["total_jobs"] == 2
    assert summary["total_executions"] == 2
    assert summary["execution_counts"]["completed"] == 2


def test_worker_health_exposes_monitoring_fields(tmp_path):
    store = SchedulerStore(tmp_path / "worker-health.db")
    engine = SchedulerEngine(store, lambda job: "ok")
    worker = SchedulerWorker(engine, poll_interval=0.05)

    health = worker.health
    assert health["state"] == "stopped"
    assert health["successful_cycles"] == 0
    assert health["jobs_processed"] == 0
    assert health["loop_errors"] == 0
    assert health["last_error"] is None

def test_worker_health_tracks_runtime_lifecycle():
    import time

    class RuntimeEngine:
        def run_pending(self, limit=10):
            return [{"status": "completed"}]

    worker = SchedulerWorker(RuntimeEngine(), poll_interval=0.02)

    assert worker.start() is True

    deadline = time.monotonic() + 2.0
    while worker.health["successful_cycles"] < 2 and time.monotonic() < deadline:
        time.sleep(0.01)

    running_health = worker.health
    assert running_health["state"] == "running"
    assert running_health["started_at"] is not None
    assert running_health["last_cycle_at"] is not None
    assert running_health["successful_cycles"] >= 2
    assert running_health["jobs_processed"] >= 2
    assert running_health["loop_errors"] == 0
    assert running_health["last_error"] is None
    assert running_health["uptime_seconds"] > 0

    assert worker.stop(timeout=1) is True

    stopped_health = worker.health
    assert stopped_health["state"] == "stopped"
    assert stopped_health["uptime_seconds"] == 0
    assert stopped_health["successful_cycles"] >= 2
    assert stopped_health["jobs_processed"] >= 2
    assert stopped_health["last_cycle_at"] is not None

