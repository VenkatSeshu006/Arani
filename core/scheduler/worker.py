"""Arani background scheduler worker."""

import os
import threading
import time


class SchedulerWorker:
    """Runs the scheduler engine continuously in a single background thread."""

    def __init__(self, engine, poll_interval=5.0, batch_limit=10, busy_check=None, maintenance=None):
        if poll_interval <= 0:
            raise ValueError("poll_interval must be greater than zero")
        if batch_limit <= 0:
            raise ValueError("batch_limit must be greater than zero")

        self.engine = engine
        self.poll_interval = float(poll_interval)
        self.batch_limit = int(batch_limit)
        self.busy_check = busy_check
        self.maintenance = maintenance
        self._next_maintenance = 0.0

        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

        self._last_outcomes = []
        self._last_error = None
        self._loop_errors = 0
        self._successful_cycles = 0
        self._jobs_processed = 0
        self._last_cycle_at = None
        self._started_at = None

    @property
    def is_running(self):
        return self._thread is not None and self._thread.is_alive()

    @property
    def state(self):
        return "running" if self.is_running else "stopped"

    @property
    def last_outcomes(self):
        return list(self._last_outcomes)

    @property
    def last_error(self):
        return self._last_error

    @property
    def loop_errors(self):
        return self._loop_errors

    @property
    def health(self):
        now = time.time()
        return {
            "state": self.state,
            "started_at": self._started_at,
            "last_cycle_at": self._last_cycle_at,
            "successful_cycles": self._successful_cycles,
            "jobs_processed": self._jobs_processed,
            "loop_errors": self._loop_errors,
            "last_error": self._last_error,
            "uptime_seconds": (
                max(0.0, now - self._started_at) if self.is_running and self._started_at else 0.0
            ),
        }

    def start(self):
        """Start the worker. Returns False if already running."""
        with self._lock:
            if self.is_running:
                return False

            store = getattr(self.engine, "store", None)
            lease = None
            if os.name == "nt" and getattr(store, "db_path", None):
                import msvcrt
                lease = open(str(store.db_path) + ".worker.lock", "a+b")
                lease.seek(0)
                try:
                    msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError as exc:
                    lease.close()
                    if exc.errno == 13:
                        return False
                    raise
            try:
                return self._start_owned(store, lease)
            except BaseException:
                if lease:
                    lease.close()
                raise

    def _run_owned(self, lease):
        try:
            self._run()
        finally:
            if lease:
                lease.close()

    def _start_owned(self, store, lease):
        # Recover jobs left in the running state by a previous process.
        # Engines without a persistent store remain fully compatible.
        recovery = getattr(store, "recover_interrupted_jobs", None)
        if callable(recovery):
            recovery()
        prune = getattr(store, "prune_execution_history", None)
        if callable(prune):
            prune(max_age_days=30)

        self._stop_event.clear()
        self._started_at = time.time()
        self._thread = threading.Thread(
            target=self._run_owned,
            args=(lease,),
            name="AraniSchedulerWorker",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self, timeout=None):
        """Request shutdown and wait for the worker to exit.

        Returns True if stopped, False if the thread is still alive after timeout.
        """
        thread = self._thread
        if thread is None:
            return True

        self._stop_event.set()

        if thread is threading.current_thread():
            return False

        thread.join(timeout=timeout)

        if not thread.is_alive():
            with self._lock:
                if self._thread is thread:
                    self._thread = None
            return True

        return False

    def _run(self):
        while not self._stop_event.is_set():
            try:
                busy = callable(self.busy_check) and self.busy_check()
                if busy:
                    outcomes = []
                else:
                    outcomes = self.engine.run_pending(limit=self.batch_limit)
                self._last_outcomes = outcomes
                self._jobs_processed += len(outcomes)
                if self.maintenance and not busy and not outcomes and time.monotonic() >= self._next_maintenance:
                    self._next_maintenance = time.monotonic() + 300
                    self.maintenance()
                self._successful_cycles += 1
                self._last_error = None
                self._last_cycle_at = time.time()
            except Exception as exc:
                self._last_error = str(exc)
                self._loop_errors += 1
                self._last_cycle_at = time.time()

            if self._stop_event.wait(self.poll_interval):
                break
