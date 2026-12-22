"""Arani Scheduler 10B tests."""

from datetime import datetime, timezone, timedelta

from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.engine import SchedulerEngine, RetryableTaskError

BASE = datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)
BASE_ISO = BASE.isoformat()


class FakeClock:
    def __init__(self, current):
        self.current = current

    def __call__(self):
        return self.current

    def advance(self, seconds):
        self.current += timedelta(seconds=seconds)


def make_once(name="once", run_at=BASE_ISO):
    return ScheduledJob(name=name, task=f"task:{name}", run_at=run_at)


def make_interval(name="interval", seconds=60, run_at=BASE_ISO):
    return ScheduledJob(
        name=name,
        task=f"task:{name}",
        schedule_type="interval",
        interval_seconds=seconds,
        run_at=run_at,
    )


def test_store_initializes_database(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    assert store.db_path.exists()


def test_save_and_retrieve_job(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    job = make_once()
    store.save_job(job)
    loaded = store.get_job(job.job_id)
    assert loaded.to_dict() == job.to_dict()


def test_list_jobs(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    store.save_job(make_once("a"))
    store.save_job(make_once("b"))
    assert len(store.list_jobs()) == 2


def test_delete_job(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    job = make_once()
    store.save_job(job)
    assert store.delete_job(job.job_id)
    assert store.get_job(job.job_id) is None


def test_delete_missing_job(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    assert store.delete_job("missing") is False


def test_engine_add_persists_job(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    engine = SchedulerEngine(store, executor=lambda job: "ok", clock=lambda: BASE)
    job = make_interval()
    engine.add_job(job)
    saved = store.get_job(job.job_id)
    assert saved is not None
    assert saved.next_run == BASE_ISO


def test_future_job_not_claimed(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    future = BASE + timedelta(minutes=5)
    store.save_job(make_once(run_at=future.isoformat()))
    assert store.claim_due_jobs(BASE) == []


def test_due_once_job_claimed(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    store.save_job(make_once())
    claimed = store.claim_due_jobs(BASE)
    assert len(claimed) == 1
    assert claimed[0].status == "running"
    assert claimed[0].attempts == 1


def test_claimed_job_not_claimed_twice(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    store.save_job(make_once())
    assert len(store.claim_due_jobs(BASE)) == 1
    assert store.claim_due_jobs(BASE) == []


def test_disabled_job_not_claimed(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    job = make_once()
    job.enabled = False
    store.save_job(job)
    assert store.claim_due_jobs(BASE) == []


def test_paused_job_not_claimed(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    job = make_once()
    job.status = "paused"
    store.save_job(job)
    assert store.claim_due_jobs(BASE) == []


def test_once_success_completes(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    executed = []
    engine = SchedulerEngine(
        store,
        executor=lambda job: executed.append(job.task) or "done",
        clock=lambda: BASE,
    )
    job = make_once()
    engine.add_job(job)
    outcomes = engine.run_pending()
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "completed"
    assert executed == [job.task]
    assert store.get_job(job.job_id).status == "completed"


def test_interval_success_reschedules(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    clock = FakeClock(BASE)
    engine = SchedulerEngine(store, executor=lambda job: "ok", clock=clock)
    job = make_interval(seconds=60)
    engine.add_job(job)
    outcomes = engine.run_pending()
    saved = store.get_job(job.job_id)
    assert outcomes[0]["status"] == "pending"
    assert saved.next_run == (BASE + timedelta(seconds=60)).isoformat()


def test_interval_runs_again_when_due(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    clock = FakeClock(BASE)
    executed = []
    engine = SchedulerEngine(
        store, executor=lambda job: executed.append(1) or "ok", clock=clock
    )
    engine.add_job(make_interval(seconds=30))

    engine.run_pending()
    assert len(executed) == 1
    clock.advance(29)
    engine.run_pending()
    assert len(executed) == 1
    clock.advance(1)
    engine.run_pending()
    assert len(executed) == 2


def test_executor_failure_isolated(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    store.save_job(make_once("good"))
    store.save_job(make_once("bad"))

    def executor(job):
        if job.name == "bad":
            raise RuntimeError("simulated failure")
        return "success"

    engine = SchedulerEngine(store, executor=executor, clock=lambda: BASE)
    outcomes = engine.run_pending()
    assert len(outcomes) == 2
    assert any(item["status"] == "completed" for item in outcomes)
    assert any(item["status"] == "failed" for item in outcomes)


def test_run_pending_limit(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    for i in range(5):
        store.save_job(make_once(str(i)))
    engine = SchedulerEngine(store, executor=lambda job: "ok", clock=lambda: BASE)
    assert len(engine.run_pending(limit=2)) == 2


def test_pause_resume_cancel(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    engine = SchedulerEngine(store, executor=lambda job: "ok", clock=lambda: BASE)
    job = make_once()
    engine.add_job(job)

    assert engine.pause_job(job.job_id)
    assert store.get_job(job.job_id).status == "paused"
    assert engine.resume_job(job.job_id)
    assert store.get_job(job.job_id).status == "pending"
    assert engine.cancel_job(job.job_id)

    cancelled = store.get_job(job.job_id)
    assert cancelled.status == "cancelled"
    assert cancelled.enabled is False


def test_missing_job_controls(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    engine = SchedulerEngine(store, executor=lambda job: "ok", clock=lambda: BASE)
    assert not engine.pause_job("missing")
    assert not engine.resume_job("missing")
    assert not engine.cancel_job("missing")


def test_persistence_across_store_instances(tmp_path):
    path = tmp_path / "scheduler.db"
    first = SchedulerStore(path)
    job = make_once()
    first.save_job(job)

    second = SchedulerStore(path)
    loaded = second.get_job(job.job_id)
    assert loaded is not None
    assert loaded.name == job.name

def test_start_execution_failure_does_not_leave_job_running(tmp_path):
    store = SchedulerStore(tmp_path / "start-execution-failure.db")
    engine = SchedulerEngine(store, executor=lambda job: "ok", clock=lambda: BASE)
    job = make_once("start-execution-failure")
    engine.add_job(job)

    def fail_start_execution(*args, **kwargs):
        raise RuntimeError("execution history unavailable")

    store.start_execution = fail_start_execution

    outcomes = engine.run_pending()

    saved = store.get_job(job.job_id)
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "failed"
    assert outcomes[0]["retryable"] is False
    assert saved.status == "failed"
    assert saved.last_error == "execution history unavailable"

def test_finish_execution_failure_does_not_reverse_completed_job(tmp_path):
    store = SchedulerStore(tmp_path / "finish-execution-failure.db")
    engine = SchedulerEngine(store, executor=lambda job: "success-result", clock=lambda: BASE)
    job = make_once("finish-execution-failure")
    engine.add_job(job)

    original_finish_execution = store.finish_execution

    def fail_finish_execution(*args, **kwargs):
        raise RuntimeError("execution history finalization unavailable")

    store.finish_execution = fail_finish_execution

    outcomes = engine.run_pending()

    saved = store.get_job(job.job_id)
    assert saved.status == "completed"
    assert saved.last_result == "success-result"
    assert outcomes[0]["status"] == "completed"

    store.finish_execution = original_finish_execution

def test_retry_execution_history_failure_preserves_retry_state(tmp_path):
    store = SchedulerStore(tmp_path / "retry-history-failure.db")

    def executor(job):
        raise RetryableTaskError("temporary failure")

    engine = SchedulerEngine(
        store,
        executor=executor,
        clock=lambda: BASE,
        retry_base_seconds=5,
    )
    job = make_once("retry-history-failure")
    engine.add_job(job)

    def fail_finish_execution(*args, **kwargs):
        raise RuntimeError("retry history unavailable")

    store.finish_execution = fail_finish_execution

    outcomes = engine.run_pending()

    saved = store.get_job(job.job_id)
    assert saved.status == "pending"
    assert outcomes[0]["status"] == "pending"
    assert outcomes[0]["retryable"] is True
    assert outcomes[0]["execution_history_error"] == "retry history unavailable"

def test_permanent_failure_history_error_preserves_failed_job(tmp_path):
    store = SchedulerStore(tmp_path / "permanent-history-failure.db")
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RuntimeError("permanent task error")),
        clock=lambda: BASE,
    )
    job = make_once("permanent-history-failure")
    engine.add_job(job)

    def fail_finish_execution(*args, **kwargs):
        raise RuntimeError("failure history unavailable")

    store.finish_execution = fail_finish_execution

    outcomes = engine.run_pending()

    saved = store.get_job(job.job_id)
    assert saved.status == "failed"
    assert saved.last_error == "permanent task error"
    assert outcomes[0]["status"] == "failed"
    assert outcomes[0]["retryable"] is False
    assert outcomes[0]["execution_history_error"] == "failure history unavailable"

def test_finish_job_success_failure_is_handled_without_double_finalization(tmp_path):
    store = SchedulerStore(tmp_path / "finish-job-success-failure.db")
    engine = SchedulerEngine(store, executor=lambda job: "success-result", clock=lambda: BASE)
    job = make_once("finish-job-success-failure")
    engine.add_job(job)

    original_finish_job = store.finish_job
    calls = {"count": 0}

    def fail_success_persistence(job_arg, now, success, **kwargs):
        calls["count"] += 1
        if success:
            raise RuntimeError("completion persistence unavailable")
        return original_finish_job(job_arg, now, success, **kwargs)

    store.finish_job = fail_success_persistence

    outcomes = engine.run_pending()

    saved = store.get_job(job.job_id)
    history = store.list_execution_history(job.job_id)
    assert calls["count"] == 1
    assert saved.status == "running"
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "running"
    assert outcomes[0]["result"] == "success-result"
    assert outcomes[0]["state_persistence_error"] == "completion persistence unavailable"
    assert history[0]["status"] == "completed"
    assert history[0]["result"] == "success-result"

def test_missing_job_after_completion_persistence_failure_does_not_crash(tmp_path):
    store = SchedulerStore(tmp_path / "missing-job-after-persistence-failure.db")
    engine = SchedulerEngine(store, executor=lambda job: "success-result", clock=lambda: BASE)
    job = make_once("missing-job-after-persistence-failure")
    engine.add_job(job)

    store.finish_job = lambda *args, **kwargs: (_ for _ in ()).throw(
        RuntimeError("completion persistence unavailable")
    )
    store.get_job = lambda job_id: None

    outcomes = engine.run_pending()

    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "running"
    assert outcomes[0]["result"] == "success-result"
    assert outcomes[0]["state_persistence_error"] == "completion persistence unavailable"


def test_successful_executor_with_completion_persistence_failure_preserves_truth(tmp_path):
    store = SchedulerStore(tmp_path / "success-completion-persistence-failure.db")
    engine = SchedulerEngine(
        store,
        executor=lambda job: "success-result",
        clock=lambda: BASE,
    )
    job = make_once("success-completion-persistence-failure")
    engine.add_job(job)

    original_finish_job = store.finish_job

    def fail_success_persistence(job_arg, now, success, **kwargs):
        if success:
            raise RuntimeError("completion persistence unavailable")
        return original_finish_job(job_arg, now, success, **kwargs)

    store.finish_job = fail_success_persistence

    outcomes = engine.run_pending()

    saved = store.get_job(job.job_id)
    history = store.list_execution_history(job.job_id)

    assert saved.status == "running"
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "running"
    assert outcomes[0]["result"] == "success-result"
    assert outcomes[0]["state_persistence_error"] == "completion persistence unavailable"
    assert history[0]["status"] == "completed"
    assert history[0]["result"] == "success-result"


def test_retry_job_state_persistence_failure_is_reported(tmp_path):
    store = SchedulerStore(tmp_path / "retry-state-persistence-failure.db")

    def executor(job):
        raise RetryableTaskError("temporary task failure")

    engine = SchedulerEngine(
        store,
        executor=executor,
        clock=lambda: BASE,
        retry_base_seconds=5,
    )
    job = make_once("retry-state-persistence-failure")
    engine.add_job(job)

    original_finish_job = store.finish_job

    def fail_retry_state_persistence(job_arg, now, success, **kwargs):
        if not success:
            raise RuntimeError("retry state persistence unavailable")
        return original_finish_job(job_arg, now, success, **kwargs)

    store.finish_job = fail_retry_state_persistence

    outcomes = engine.run_pending()

    saved = SchedulerStore(tmp_path / "retry-state-persistence-failure.db").get_job(job.job_id)
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "running"
    assert outcomes[0]["state_persistence_error"] == "retry state persistence unavailable"
    assert outcomes[0]["retryable"] is True
    assert outcomes[0]["retry_delay_seconds"] is None
    assert saved.status == "running"

def test_permanent_failure_job_state_persistence_failure_is_reported(tmp_path):
    db_path = tmp_path / "permanent-state-persistence-failure.db"
    store = SchedulerStore(db_path)
    engine = SchedulerEngine(
        store,
        executor=lambda job: (_ for _ in ()).throw(RuntimeError("permanent task error")),
        clock=lambda: BASE,
    )
    job = make_once("permanent-state-persistence-failure")
    engine.add_job(job)

    def fail_failure_persistence(job_arg, now, success, **kwargs):
        if not success:
            raise RuntimeError("failure state persistence unavailable")
        return store.save_job(job_arg)

    store.finish_job = fail_failure_persistence

    outcomes = engine.run_pending()

    saved = SchedulerStore(db_path).get_job(job.job_id)
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "running"
    assert outcomes[0]["state_persistence_error"] == "failure state persistence unavailable"
    assert outcomes[0]["retryable"] is False
    assert saved.status == "running"




def test_cancel_in_batch_and_during_execution(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    calls = []
    first, second = make_interval(), make_once()
    def execute(job):
        calls.append(job.job_id)
        engine.cancel_job(second.job_id)
        engine.cancel_job(first.job_id)
        return "finished"
    engine = SchedulerEngine(store, execute, clock=lambda: BASE)
    engine.add_job(first)
    engine.add_job(second)
    engine.run_pending()
    assert calls == [first.job_id]
    assert all(row.status == "cancelled" for row in store.list_jobs())


def test_expired_approval_and_duplicate_start(tmp_path):
    store = SchedulerStore(tmp_path / "jobs.db")
    calls = []
    engine = SchedulerEngine(store, calls.append, clock=lambda: BASE)
    job = make_once()
    job.metadata = {"approval_expires_at": BASE_ISO}
    engine.add_job(job)
    assert "expired" in engine.run_pending()[0]["error"]
    assert not calls
    engine.add_job(make_once("next"))
    claimed, = store.claim_due_jobs(BASE)
    assert store.start_execution(claimed, BASE, require_claim=True)
    assert not store.start_execution(claimed, BASE, require_claim=True)
