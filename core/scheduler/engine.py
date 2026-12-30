"""Arani Scheduling Engine."""

import json
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from typing import Callable

from core.sandbox.docker_backend import DockerSandboxBackend
from core.scheduler.models import ScheduledJob, utc_now
from core.scheduler.store import SchedulerStore, parse_datetime


class RetryableTaskError(Exception):
    """Explicitly marks an execution failure as safe to retry."""



class SchedulerEngine:
    def __init__(
        self,
        store: SchedulerStore,
        executor: Callable[[ScheduledJob], object],
        clock: Callable[[], datetime] | None = None,
        retry_base_seconds: float = 5.0,
        retry_max_seconds: float = 300.0,
        *, reminder_network: bool = False,
    ):
        if retry_base_seconds < 0:
            raise ValueError("retry_base_seconds must be non-negative")
        if retry_max_seconds < 0:
            raise ValueError("retry_max_seconds must be non-negative")

        self.store = store
        self.executor = executor
        self.reminder_network = reminder_network is True
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.retry_base_seconds = float(retry_base_seconds)
        self.retry_max_seconds = float(retry_max_seconds)

    def add_job(self, job):
        if job.schedule_type == "interval" and job.next_run is None:
            job.next_run = job.run_at or job.created_at
        return self.store.save_job(job)

    def run_pending(self, limit=10, *, reminder_target=None):
        now = self.clock()
        kwargs = {"reminder_target": reminder_target} if reminder_target is not None else {}
        claimed = self.store.claim_due_jobs(now, limit=limit, **kwargs)
        outcomes = []

        for job in claimed:
            execution_id = None
            try:
                execution_id = self.store.start_execution(job, started_at=self.clock(), require_claim=True)
                if execution_id is None:
                    continue
                if "approval_expires_at" in (job.metadata or {}):
                    deadline = parse_datetime(str(job.metadata["approval_expires_at"]))
                    if self.clock() >= deadline:
                        raise PermissionError("Scheduled approval expired. Renew before requeueing.")
                payload = (job.metadata or {}).get("payload_type")
                if payload == "reminder":
                    # The message is user data, even when phrased as a command.
                    due = job.next_run or job.run_at
                    late = due and (now - parse_datetime(due)).total_seconds() >= 60
                    label = "Late reminder" if late else "Reminder"
                    result = f"{label}: {job.task}"
                elif payload == "script":
                    if job.metadata.get("approved") is not True:
                        raise PermissionError(
                            "Headless script cron payload requires approved=True in job metadata."
                        )
                    sandbox_mode = str(job.metadata.get("sandbox") or "auto").lower()
                    if sandbox_mode == "docker":
                        use_docker: bool | None = True
                    elif sandbox_mode == "auto":
                        use_docker = None
                    elif sandbox_mode == "host":
                        use_docker = False
                    else:
                        raise ValueError(f"Unsupported sandbox mode: {sandbox_mode!r}")
                    result = self._run_headless_script(job.task, use_docker=use_docker)
                else:
                    result = self.executor(job)
                from core.verification import result_problem
                if problem := result_problem(result):
                    raise ValueError(f"Scheduled result rejected: {problem}")
                state_persistence_error = None
                try:
                    finished = self.store.finish_job(
                        job, self.clock(), success=True, result=result
                    )
                except Exception as state_exc:
                    state_persistence_error = str(state_exc)
                    finished = self.store.get_job(job.job_id) or job

                execution_history_error = None
                try:
                    self.store.finish_execution(
                        execution_id,
                        finished_at=self.clock(),
                        status="completed",
                        result=result,
                    )
                except Exception as history_exc:
                    execution_history_error = str(history_exc)

                meta = getattr(job, "metadata", None)
                delivery_error = None
                deliver = isinstance(meta, dict) and meta.get("delivery_channel") and meta.get("delivery_target")
                if deliver:
                    if state_persistence_error is not None or execution_history_error is not None:
                        delivery_error = "Delivery withheld because completion could not be persisted."
                    elif finished.status in {"cancelled", "paused"}:
                        delivery_error = "Delivery withheld because the job was cancelled or paused."
                if (deliver and delivery_error is None and payload == "reminder"
                        and meta["delivery_channel"] == "api" and str(meta["delivery_target"]).startswith("native-")):
                    self.store.native_notices(meta["delivery_target"], str(result))
                    deliver = False
                if deliver and delivery_error is None:
                    try:
                        from integrations.channels.daemon import deliver_cron_result
                        receipt = deliver_cron_result(
                            meta["delivery_channel"],
                            str(meta["delivery_target"]),
                            str(result),
                            allow_network=(self.reminder_network if payload == "reminder"
                                           else bool(meta.get("allow_network", False))),
                        )
                        if getattr(receipt, "delivered", None) is False:
                            raise RuntimeError(receipt.error or "Channel rejected delivery.")
                    except Exception as deliv_exc:
                        delivery_error = str(deliv_exc)
                        try:
                            with self.store._connect() as conn:
                                row = conn.execute(
                                    "SELECT data FROM scheduler_executions WHERE execution_id = ?",
                                    (execution_id,),
                                ).fetchone()
                                if row is not None:
                                    rec = json.loads(row["data"])
                                    rec["delivery_error"] = delivery_error
                                    conn.execute(
                                        "UPDATE scheduler_executions SET data = ? WHERE execution_id = ?",
                                        (json.dumps(rec), execution_id),
                                    )
                        except Exception:
                            pass

                outcome = {
                    "job_id": job.job_id,
                    "status": finished.status,
                    "result": result,
                }
                if delivery_error is not None:
                    outcome["delivery_error"] = delivery_error
                if state_persistence_error is not None:
                    outcome["state_persistence_error"] = state_persistence_error
                if execution_history_error is not None:
                    outcome["execution_history_error"] = execution_history_error
                outcomes.append(outcome)
            except RetryableTaskError as exc:
                exponent = max(0, job.attempts - 1)
                if self.retry_base_seconds == 0 or self.retry_max_seconds == 0:
                    delay = 0.0
                elif self.retry_base_seconds >= self.retry_max_seconds:
                    delay = self.retry_max_seconds
                else:
                    delay = self.retry_base_seconds
                    for _ in range(exponent):
                        delay = min(delay * 2, self.retry_max_seconds)
                        if delay >= self.retry_max_seconds:
                            break
                state_persistence_error = None
                try:
                    finished = self.store.finish_job(
                        job,
                        self.clock(),
                        success=False,
                        error=str(exc),
                        retryable=True,
                        retry_delay_seconds=delay,
                    )
                except Exception as state_exc:
                    state_persistence_error = str(state_exc)
                    finished = self.store.get_job(job.job_id) or job

                execution_history_error = None
                if execution_id is not None:
                    try:
                        self.store.finish_execution(
                            execution_id,
                            finished_at=self.clock(),
                            status="retrying" if finished.status == "pending" else "failed",
                            error=str(exc),
                            retryable=True,
                            retry_delay_seconds=delay if finished.status == "pending" else None,
                        )
                    except Exception as history_exc:
                        execution_history_error = str(history_exc)

                outcome = {
                    "job_id": job.job_id,
                    "status": finished.status,
                    "error": str(exc),
                    "retryable": True,
                    "retry_delay_seconds": delay if finished.status == "pending" else None,
                }
                if state_persistence_error is not None:
                    outcome["state_persistence_error"] = state_persistence_error
                if execution_history_error is not None:
                    outcome["execution_history_error"] = execution_history_error
                outcomes.append(outcome)
            except Exception as exc:
                state_persistence_error = None
                try:
                    finished = self.store.finish_job(
                        job, self.clock(), success=False, error=str(exc)
                    )
                except Exception as state_exc:
                    state_persistence_error = str(state_exc)
                    finished = self.store.get_job(job.job_id) or job

                execution_history_error = None
                if execution_id is not None:
                    try:
                        self.store.finish_execution(
                            execution_id,
                            finished_at=self.clock(),
                            status="failed",
                            error=str(exc),
                            retryable=False,
                        )
                    except Exception as history_exc:
                        execution_history_error = str(history_exc)

                outcome = {
                    "job_id": job.job_id,
                    "status": finished.status,
                    "error": str(exc),
                    "retryable": False,
                }
                if state_persistence_error is not None:
                    outcome["state_persistence_error"] = state_persistence_error
                if execution_history_error is not None:
                    outcome["execution_history_error"] = execution_history_error
                outcomes.append(outcome)

        return outcomes

    def _run_headless_script(self, script: str, use_docker: bool | None = None) -> str:
        """Execute an approved headless Python script payload in an isolated subprocess or Docker."""
        if not isinstance(script, str) or not script.strip():
            raise ValueError("Headless script cron payload requires a non-empty script string.")

        backend = DockerSandboxBackend(timeout=15)
        run_in_docker = backend.is_available() if use_docker is None else bool(use_docker)

        if run_in_docker:
            res = backend.run(f"python -c {shlex.quote(script)}")
            returncode = int(res.get("returncode", 1))
            stdout = str(res.get("stdout", ""))
            stderr = str(res.get("stderr", ""))
            if returncode != 0:
                err_msg = stderr.strip() or stdout.strip()
                raise RuntimeError(
                    f"Headless script exited with code {returncode}"
                    + (f": {err_msg}" if err_msg else "")
                )
            return stdout.strip()

        proc = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            stderr = proc.stderr.strip() or proc.stdout.strip()
            raise RuntimeError(
                f"Headless script exited with code {proc.returncode}"
                + (f": {stderr}" if stderr else "")
            )
        return proc.stdout.strip()

    def requeue_failed_job(self, job_id, reset_attempts=True):
        """Manually recover a failed job and schedule it for immediate execution."""
        return self.store.requeue_failed_job(
            job_id, now=self.clock(), reset_attempts=reset_attempts
        )

    def pause_job(self, job_id):
        job = self.store.get_job(job_id)
        if job is None or job.status in {"completed", "cancelled"}:
            return False
        job.status = "paused"
        self.store.save_job(job)
        return True

    def resume_job(self, job_id):
        job = self.store.get_job(job_id)
        if job is None or job.status != "paused":
            return False
        job.status = "pending"
        self.store.save_job(job)
        return True

    def cancel_job(self, job_id):
        job = self.store.get_job(job_id)
        if job is None or job.status in {"completed", "cancelled"}:
            return False
        job.status = "cancelled"
        job.enabled = False
        self.store.save_job(job)
        return True
