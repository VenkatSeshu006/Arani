from datetime import datetime, timezone, timedelta

import pytest

from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.engine import SchedulerEngine, RetryableTaskError


BASE = datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self, current):
        self.current = current

    def __call__(self):
        return self.current

    def advance(self, seconds):
        self.current += timedelta(seconds=seconds)


def make_job(max_attempts=3):
    return ScheduledJob(
        name="retry-test",
        task="task:retry-test",
        run_at=BASE.isoformat(),
        max_attempts=max_attempts,
    )


def test_retryable_failure_returns_pending(tmp_path):
    store = SchedulerStore(tmp_path / "retry.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RetryableTaskError("temporary")),
        clock=clock,
    )
    job = make_job()
    engine.add_job(job)

    result = engine.run_pending()[0]
    saved = store.get_job(job.job_id)

    assert result["status"] == "pending"
    assert result["retryable"] is True
    assert saved.status == "pending"
    assert saved.last_error == "temporary"
    assert saved.next_run == (BASE + timedelta(seconds=5)).isoformat()


def test_retry_backoff_is_exponential(tmp_path):
    store = SchedulerStore(tmp_path / "retry.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RetryableTaskError("temporary")),
        clock=clock,
        retry_base_seconds=5,
    )
    job = make_job(max_attempts=4)
    engine.add_job(job)

    first = engine.run_pending()[0]
    assert first["retry_delay_seconds"] == 5

    clock.advance(5)
    second = engine.run_pending()[0]
    assert second["retry_delay_seconds"] == 10

    clock.advance(10)
    third = engine.run_pending()[0]
    assert third["retry_delay_seconds"] == 20


def test_retry_delay_respects_maximum_cap(tmp_path):
    store = SchedulerStore(tmp_path / "retry.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RetryableTaskError("temporary")),
        clock=clock,
        retry_base_seconds=10,
        retry_max_seconds=15,
    )
    job = make_job(max_attempts=4)
    engine.add_job(job)

    engine.run_pending()
    clock.advance(10)
    engine.run_pending()
    clock.advance(15)
    result = engine.run_pending()[0]

    assert result["retry_delay_seconds"] == 15


def test_retry_exhaustion_marks_failed(tmp_path):
    store = SchedulerStore(tmp_path / "retry.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RetryableTaskError("still failing")),
        clock=clock,
        retry_base_seconds=1,
    )
    job = make_job(max_attempts=2)
    engine.add_job(job)

    engine.run_pending()
    clock.advance(1)
    final = engine.run_pending()[0]

    assert final["status"] == "failed"
    assert store.get_job(job.job_id).status == "failed"
    assert store.get_job(job.job_id).attempts == 2


def test_non_retryable_exception_fails_immediately(tmp_path):
    store = SchedulerStore(tmp_path / "retry.db")
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(ValueError("permanent")),
        clock=lambda: BASE,
    )
    job = make_job(max_attempts=5)
    engine.add_job(job)

    result = engine.run_pending()[0]

    assert result["status"] == "failed"
    assert result["retryable"] is False
    assert store.get_job(job.job_id).attempts == 1


def test_retryable_failure_with_zero_attempt_budget_fails(tmp_path):
    store = SchedulerStore(tmp_path / "retry.db")
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RetryableTaskError("temporary")),
        clock=lambda: BASE,
    )
    job = make_job(max_attempts=0)
    engine.add_job(job)

    result = engine.run_pending()[0]

    assert result["status"] == "failed"


def test_retry_configuration_validation():
    store = SchedulerStore(":memory:")
    with pytest.raises(ValueError):
        SchedulerEngine(store, lambda job: None, retry_base_seconds=-1)
    with pytest.raises(ValueError):
        SchedulerEngine(store, lambda job: None, retry_max_seconds=-1)


def test_retry_delay_is_persisted_across_store_instances(tmp_path):
    path = tmp_path / "retry.db"
    store = SchedulerStore(path)
    clock = FakeClock(BASE)
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RetryableTaskError("temporary")),
        clock=clock,
    )
    job = make_job()
    engine.add_job(job)
    engine.run_pending()

    restarted_store = SchedulerStore(path)
    loaded = restarted_store.get_job(job.job_id)

    assert loaded.status == "pending"
    assert loaded.next_run == (BASE + timedelta(seconds=5)).isoformat()
    assert loaded.attempts == 1
