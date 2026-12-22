import threading
import time

import pytest

from core.scheduler.worker import SchedulerWorker


class FakeEngine:
    def __init__(self):
        self.calls = 0
        self.limit_values = []
        self.lock = threading.Lock()

    def run_pending(self, limit=10):
        with self.lock:
            self.calls += 1
            self.limit_values.append(limit)
        return [{"status": "ok", "call": self.calls}]


class FlakyEngine:
    def __init__(self, failures=1):
        self.calls = 0
        self.failures = failures
        self.lock = threading.Lock()

    def run_pending(self, limit=10):
        with self.lock:
            self.calls += 1
            call = self.calls
        if call <= self.failures:
            raise RuntimeError(f"failure-{call}")
        return [{"status": "ok"}]


def wait_for(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_worker_initial_state():
    worker = SchedulerWorker(FakeEngine())
    assert worker.state == "stopped"
    assert worker.is_running is False


def test_worker_rejects_invalid_poll_interval():
    with pytest.raises(ValueError):
        SchedulerWorker(FakeEngine(), poll_interval=0)


def test_worker_rejects_invalid_batch_limit():
    with pytest.raises(ValueError):
        SchedulerWorker(FakeEngine(), batch_limit=0)


def test_worker_starts():
    worker = SchedulerWorker(FakeEngine(), poll_interval=0.05)
    assert worker.start() is True
    assert wait_for(lambda: worker.is_running)
    assert worker.state == "running"
    worker.stop(timeout=1)


def test_worker_start_is_idempotent():
    worker = SchedulerWorker(FakeEngine(), poll_interval=0.05)
    assert worker.start() is True
    assert worker.start() is False
    worker.stop(timeout=1)


def test_worker_runs_scheduler_repeatedly():
    engine = FakeEngine()
    worker = SchedulerWorker(engine, poll_interval=0.03)
    worker.start()

    assert wait_for(lambda: engine.calls >= 3)
    worker.stop(timeout=1)

    assert engine.calls >= 3


def test_worker_passes_batch_limit():
    engine = FakeEngine()
    worker = SchedulerWorker(engine, poll_interval=0.02, batch_limit=4)
    worker.start()

    assert wait_for(lambda: engine.calls >= 1)
    worker.stop(timeout=1)

    assert all(value == 4 for value in engine.limit_values)


def test_worker_stops_cleanly():
    worker = SchedulerWorker(FakeEngine(), poll_interval=0.05)
    worker.start()
    assert wait_for(lambda: worker.is_running)

    assert worker.stop(timeout=1) is True
    assert worker.state == "stopped"


def test_stop_before_start_is_safe():
    worker = SchedulerWorker(FakeEngine())
    assert worker.stop() is True
    assert worker.state == "stopped"


def test_worker_stop_is_idempotent():
    worker = SchedulerWorker(FakeEngine(), poll_interval=0.05)
    worker.start()

    assert worker.stop(timeout=1) is True
    assert worker.stop(timeout=1) is True


def test_worker_recovers_from_loop_exception():
    engine = FlakyEngine(failures=1)
    worker = SchedulerWorker(engine, poll_interval=0.03)
    worker.start()

    assert wait_for(lambda: engine.calls >= 2)
    assert wait_for(lambda: worker.last_outcomes == [{"status": "ok"}])

    worker.stop(timeout=1)

    assert worker.loop_errors >= 1
    assert worker.last_error is None


def test_worker_records_loop_error():
    engine = FlakyEngine(failures=100)
    worker = SchedulerWorker(engine, poll_interval=0.03)
    worker.start()

    assert wait_for(lambda: worker.loop_errors >= 1)
    assert worker.last_error is not None
    assert "failure-" in worker.last_error

    worker.stop(timeout=1)


def test_worker_exposes_last_outcomes():
    engine = FakeEngine()
    worker = SchedulerWorker(engine, poll_interval=0.03)
    worker.start()

    assert wait_for(lambda: len(worker.last_outcomes) > 0)
    worker.stop(timeout=1)

    assert worker.last_outcomes[0]["status"] == "ok"


def test_worker_thread_is_daemon():
    worker = SchedulerWorker(FakeEngine(), poll_interval=0.05)
    worker.start()

    assert wait_for(lambda: worker.is_running)
    assert worker._thread.daemon is True

    worker.stop(timeout=1)


def test_worker_timeout_prevents_overlapping_restart():
    class BlockingEngine:
        def __init__(self):
            self.entered = threading.Event()
            self.release = threading.Event()
            self.calls = 0

        def run_pending(self, limit=10):
            self.calls += 1
            self.entered.set()
            self.release.wait(timeout=3)
            return []

    engine = BlockingEngine()
    worker = SchedulerWorker(engine, poll_interval=0.02)

    assert worker.start() is True
    assert engine.entered.wait(timeout=1)

    assert worker.stop(timeout=0.01) is False
    assert worker.is_running is True
    assert worker.start() is False

    engine.release.set()
    assert wait_for(lambda: not worker.is_running)

    previous_calls = engine.calls
    assert worker.start() is True
    assert wait_for(lambda: engine.calls > previous_calls)
    assert worker.stop(timeout=1) is True


def test_worker_restarts_after_stop():
    engine = FakeEngine()
    worker = SchedulerWorker(engine, poll_interval=0.03)

    assert worker.start() is True
    assert wait_for(lambda: engine.calls >= 1)
    assert worker.stop(timeout=1) is True

    previous_calls = engine.calls
    assert worker.start() is True
    assert wait_for(lambda: engine.calls > previous_calls)

    worker.stop(timeout=1)

class RecoveryStore:
    def __init__(self):
        self.calls = 0

    def recover_interrupted_jobs(self):
        self.calls += 1
        return []


class EngineWithRecovery:
    def __init__(self, store):
        self.store = store
        self.calls = 0

    def run_pending(self, limit=10):
        self.calls += 1
        return []


class RecoveryFailureStore:
    def recover_interrupted_jobs(self):
        raise RuntimeError("recovery-failed")


class EngineWithRecoveryFailure:
    def __init__(self):
        self.store = RecoveryFailureStore()

    def run_pending(self, limit=10):
        return []


def test_worker_runs_recovery_before_starting_thread():
    store = RecoveryStore()
    engine = EngineWithRecovery(store)
    worker = SchedulerWorker(engine, poll_interval=0.02)

    assert worker.start() is True
    assert store.calls == 1
    assert wait_for(lambda: engine.calls >= 1)
    worker.stop(timeout=1)


def test_worker_does_not_start_if_recovery_fails():
    worker = SchedulerWorker(EngineWithRecoveryFailure(), poll_interval=0.02)

    with pytest.raises(RuntimeError, match="recovery-failed"):
        worker.start()

    assert worker.is_running is False
    assert worker.state == "stopped"

