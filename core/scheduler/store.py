"""Arani Scheduler SQLite persistence."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

from core.scheduler.models import ScheduledJob, utc_now


def parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class SchedulerStore:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self):
        # SQLite's own context manager finishes the transaction but leaves the file open.
        with closing(sqlite3.connect(self.db_path, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def _initialize(self):
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS scheduled_jobs (
                    job_id TEXT PRIMARY KEY,
                    data TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS scheduler_executions (
                    execution_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    data TEXT NOT NULL
                )
            """)

    def save_job(self, job):
        job.updated_at = utc_now()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO scheduled_jobs (job_id, data) VALUES (?, ?)",
                (job.job_id, json.dumps(job.to_dict())),
            )
        return job.job_id

    def get_job(self, job_id):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data FROM scheduled_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        if row is None:
            return None
        return ScheduledJob.from_dict(json.loads(row["data"]))

    def list_jobs(self):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT data FROM scheduled_jobs ORDER BY rowid"
            ).fetchall()
        return [ScheduledJob.from_dict(json.loads(row["data"])) for row in rows]

    def pending_reminders(self, channel, target, *, timers_only=False, cancel_prefix=None, undo_latest=False):
        """Select within one delivery identity and cancel only a unique pending match."""
        if not target and channel != "cli":
            return []
        with self._connect() as conn:
            if cancel_prefix is not None or undo_latest:
                conn.execute("BEGIN IMMEDIATE")
            matches = []
            for row in conn.execute("SELECT data FROM scheduled_jobs"):
                data = json.loads(row["data"])
                meta = data.get("metadata") or {}
                if (data.get("status") != "pending" or not data.get("enabled")
                        or meta.get("payload_type") != "reminder"
                        or meta.get("delivery_channel") != channel
                        or meta.get("delivery_target") != target
                        or (timers_only and not meta.get("timer"))
                        or not data["job_id"].startswith(cancel_prefix or "")):
                    continue
                matches.append(ScheduledJob.from_dict(data))
            if undo_latest and matches:
                job = max(matches, key=lambda item: parse_datetime(item.created_at))
                matches = [job] if job.last_run is None else []
            if (cancel_prefix is not None or undo_latest) and len(matches) == 1:
                job = matches[0]
                job.update_status("cancelled")
                job.enabled = False
                conn.execute("UPDATE scheduled_jobs SET data = ? WHERE job_id = ?",
                             (json.dumps(job.to_dict()), job.job_id))
            return sorted(matches, key=lambda job: job.next_run or job.run_at or "")

    def native_notices(self, target, message=None):
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE IF NOT EXISTS native_notices(target TEXT, message TEXT)")
            if message is not None:
                conn.execute("INSERT INTO native_notices VALUES(?,?)", (target, message))
                return
            rows = conn.execute("SELECT message FROM native_notices WHERE target=? ORDER BY rowid", (target,)).fetchall()
            conn.execute("DELETE FROM native_notices WHERE target=?", (target,))
            return [row[0] for row in rows]

    def delete_job(self, job_id):
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM scheduled_jobs WHERE job_id = ?", (job_id,)
            )
            return cursor.rowcount > 0

    def claim_due_jobs(self, now, limit=10, *, reminder_target=None):
        if limit <= 0:
            return []

        claimed = []
        now_utc = now.astimezone(timezone.utc)

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT job_id, data FROM scheduled_jobs ORDER BY rowid"
            ).fetchall()

            for row in rows:
                if len(claimed) >= limit:
                    break

                job = ScheduledJob.from_dict(json.loads(row["data"]))

                if not job.enabled or job.status != "pending":
                    continue

                if reminder_target is not None and (
                    job.metadata.get("payload_type") != "reminder"
                    or job.metadata.get("delivery_channel") != "api"
                    or job.metadata.get("delivery_target") != reminder_target
                ):
                    continue
                due_value = job.next_run or job.run_at or job.created_at
                if parse_datetime(due_value) > now_utc:
                    continue

                job.status = "running"
                job.attempts += 1
                job.last_run = now_utc.isoformat()
                job.updated_at = now_utc.isoformat()

                conn.execute(
                    "UPDATE scheduled_jobs SET data = ? WHERE job_id = ?",
                    (json.dumps(job.to_dict()), job.job_id),
                )
                claimed.append(job)

        return claimed

    def recover_interrupted_jobs(self, now=None):
        """Mark jobs left running after a crash as failed for safe manual recovery."""
        now = now or datetime.now(timezone.utc)
        now_utc = now.astimezone(timezone.utc)
        recovered = []

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT job_id, data FROM scheduled_jobs ORDER BY rowid"
            ).fetchall()

            for row in rows:
                job = ScheduledJob.from_dict(json.loads(row["data"]))

                # Reconcile orphaned running execution records independently
                # of the current job state.
                execution_rows = conn.execute(
                    "SELECT execution_id, data FROM scheduler_executions "
                    "WHERE job_id = ? ORDER BY rowid",
                    (job.job_id,),
                ).fetchall()

                for execution_row in execution_rows:
                    record = json.loads(execution_row["data"])
                    if record.get("status") != "running":
                        continue

                    started = parse_datetime(record["started_at"])
                    record["status"] = "failed"
                    record["finished_at"] = now_utc.isoformat()
                    record["duration_seconds"] = max(
                        0.0,
                        (now_utc - started.astimezone(timezone.utc)).total_seconds(),
                    )
                    record["error"] = (
                        "Interrupted by scheduler restart; manual recovery required."
                    )
                    record["retryable"] = False
                    record["retry_delay_seconds"] = None

                    conn.execute(
                        "UPDATE scheduler_executions SET data = ? "
                        "WHERE execution_id = ?",
                        (json.dumps(record), execution_row["execution_id"]),
                    )

                if job.status != "running":
                    continue

                job.status = "failed"
                interruption_error = (
                    "Interrupted by scheduler restart; manual recovery required."
                )
                job.last_error = interruption_error
                job.updated_at = now_utc.isoformat()

                history = job.metadata.setdefault("failure_history", [])
                history.append({
                    "attempt": job.attempts,
                    "timestamp": now_utc.isoformat(),
                    "error": interruption_error,
                    "retryable": False,
                    "retry_scheduled": False,
                    "retry_delay_seconds": 0,
                    "final_status": "failed",
                    "interrupted": True,
                })

                conn.execute(
                    "UPDATE scheduled_jobs SET data = ? WHERE job_id = ?",
                    (json.dumps(job.to_dict()), job.job_id),
                )

                recovered.append(job)

        return recovered

    def requeue_failed_job(self, job_id, now=None, reset_attempts=True):
        """Safely requeue a terminally failed job while preserving failure history."""
        now = now or datetime.now(timezone.utc)
        now_utc = now.astimezone(timezone.utc)

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT data FROM scheduled_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()

            if row is None:
                return None

            job = ScheduledJob.from_dict(json.loads(row["data"]))
            if job.status != "failed":
                return None

            job.status = "pending"
            job.enabled = True
            job.next_run = now_utc.isoformat()
            job.last_error = None
            if reset_attempts:
                job.attempts = 0

            job.metadata.setdefault("recovery_history", []).append({
                "timestamp": now_utc.isoformat(),
                "action": "manual_requeue",
                "attempts_reset": bool(reset_attempts),
            })
            job.updated_at = now_utc.isoformat()

            conn.execute(
                "UPDATE scheduled_jobs SET data = ? WHERE job_id = ?",
                (json.dumps(job.to_dict()), job.job_id),
            )

        return job

    def start_execution(self, job, started_at=None, *, require_claim=False):
        """Persist a new execution-attempt record."""
        import uuid

        started_at = started_at or datetime.now(timezone.utc)
        started_utc = started_at.astimezone(timezone.utc)
        execution_id = str(uuid.uuid4())
        record = {
            "execution_id": execution_id,
            "job_id": job.job_id,
            "job_name": job.name,
            "task": job.task,
            "attempt": job.attempts,
            "status": "running",
            "started_at": started_utc.isoformat(),
            "finished_at": None,
            "duration_seconds": None,
            "result": None,
            "error": None,
            "retryable": False,
            "retry_delay_seconds": None,
        }
        with self._connect() as conn:
            if require_claim:
                # Validate and consume the exact claim under the same writer lock.
                conn.execute("BEGIN IMMEDIATE")
                current = conn.execute("SELECT data FROM scheduled_jobs WHERE job_id = ?",
                                       (job.job_id,)).fetchone()
                if not current or job.status != "running" or json.loads(current["data"]) != job.to_dict():
                    return None
                if conn.execute("SELECT 1 FROM scheduler_executions WHERE job_id = ? "
                                "AND json_extract(data, '$.status') = 'running'", (job.job_id,)).fetchone():
                    return None
            conn.execute(
                "INSERT INTO scheduler_executions (execution_id, job_id, data) VALUES (?, ?, ?)",
                (execution_id, job.job_id, json.dumps(record)),
            )
        return execution_id

    def finish_execution(
        self, execution_id, finished_at=None, status="completed",
        result=None, error=None, retryable=False, retry_delay_seconds=None
    ):
        """Finalize a persisted execution record."""
        finished_at = finished_at or datetime.now(timezone.utc)
        finished_utc = finished_at.astimezone(timezone.utc)

        with self._connect() as conn:
            row = conn.execute(
                "SELECT data FROM scheduler_executions WHERE execution_id = ?",
                (execution_id,),
            ).fetchone()
            if row is None:
                return None

            record = json.loads(row["data"])
            started = parse_datetime(record["started_at"])
            record["finished_at"] = finished_utc.isoformat()
            record["duration_seconds"] = max(
                0.0, (finished_utc - started.astimezone(timezone.utc)).total_seconds()
            )
            record["status"] = status
            record["result"] = str(result) if result is not None else None
            record["error"] = str(error) if error is not None else None
            record["retryable"] = bool(retryable)
            record["retry_delay_seconds"] = retry_delay_seconds

            conn.execute(
                "UPDATE scheduler_executions SET data = ? WHERE execution_id = ?",
                (json.dumps(record), execution_id),
            )
        return record

    def list_execution_history(
        self, job_id=None, status=None, since=None, until=None, limit=100
    ):
        """Query execution history with optional job, status, and time filters."""
        if limit <= 0:
            return []

        for name, value in (("since", since), ("until", until)):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() is None
            ):
                raise ValueError(f"{name} must include timezone information")

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT data FROM scheduler_executions ORDER BY rowid DESC"
            ).fetchall()

        records = [json.loads(row["data"]) for row in rows]

        if job_id is not None:
            records = [r for r in records if r["job_id"] == job_id]
        if status is not None:
            records = [r for r in records if r["status"] == status]
        if since is not None:
            since_utc = since.astimezone(timezone.utc)
            records = [
                r for r in records
                if parse_datetime(r["started_at"]) >= since_utc
            ]
        if until is not None:
            until_utc = until.astimezone(timezone.utc)
            records = [
                r for r in records
                if parse_datetime(r["started_at"]) <= until_utc
            ]

        return records[:limit]

    def prune_execution_history(self, max_age_days: int = 30, now: datetime | None = None) -> int:
        """Delete persisted execution records older than max_age_days."""
        cutoff = (now or datetime.now(timezone.utc)).astimezone(timezone.utc) - timedelta(
            days=max(1, int(max_age_days))
        )
        with self._connect() as conn:
            rows = conn.execute("SELECT execution_id, data FROM scheduler_executions").fetchall()
            stale_ids = []
            for row in rows:
                try:
                    rec = json.loads(row["data"])
                    started = parse_datetime(rec["started_at"]).astimezone(timezone.utc)
                    if started < cutoff:
                        stale_ids.append(row["execution_id"])
                except Exception:
                    continue
            if stale_ids:
                conn.executemany(
                    "DELETE FROM scheduler_executions WHERE execution_id = ?",
                    [(eid,) for eid in stale_ids],
                )
        return len(stale_ids)

    def get_monitoring_summary(self):
        """Return a persisted summary of current job states and execution outcomes."""
        jobs = self.list_jobs()

        job_counts = {}
        for job in jobs:
            job_counts[job.status] = job_counts.get(job.status, 0) + 1

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT json_extract(data, '$.status') AS status, COUNT(*) AS count
                FROM scheduler_executions
                GROUP BY json_extract(data, '$.status')
                """
            ).fetchall()

        execution_counts = {
            row["status"]: row["count"]
            for row in rows
        }
        total_executions = sum(execution_counts.values())

        return {
            "total_jobs": len(jobs),
            "job_counts": job_counts,
            "total_executions": total_executions,
            "execution_counts": execution_counts,
        }

    def finish_job(self, job, now, success, result=None, error=None, retryable=False, retry_delay_seconds=0):
        now_utc = now.astimezone(timezone.utc)

        claim = json.dumps(job.to_dict(), sort_keys=True)
        if success:
            job.last_result = str(result) if result is not None else None
            job.last_error = None

            if job.schedule_type == "once":
                job.status = "completed"
                job.next_run = None
            elif job.schedule_type == "cron":
                from core.scheduler.nl_cron import next_calendar
                job.status = "pending"
                job.attempts = 0
                from core.scheduler.nl_cron import cron_zone
                local = now_utc.astimezone(cron_zone(job.timezone))
                next_dt = next_calendar(job.cron_expression, local, job.metadata)
                job.next_run = next_dt.astimezone(timezone.utc).isoformat()
            else:
                job.status = "pending"
                job.attempts = 0
                step = timedelta(seconds=job.interval_seconds)
                scheduled = parse_datetime(job.next_run or job.run_at or job.created_at).astimezone(timezone.utc)
                missed = max(1, int((now_utc - scheduled) / step) + 1)
                job.next_run = (scheduled + step * missed).isoformat()
        else:
            failure_message = str(error) if error is not None else "Execution failed"
            job.last_error = failure_message

            will_retry = retryable and job.attempts < job.max_attempts
            delay = max(0, retry_delay_seconds) if will_retry else 0
            job.status = "pending" if will_retry else "failed"

            history = job.metadata.setdefault("failure_history", [])
            history.append({
                "attempt": job.attempts,
                "timestamp": now_utc.isoformat(),
                "error": failure_message,
                "retryable": bool(retryable),
                "retry_scheduled": bool(will_retry),
                "retry_delay_seconds": delay,
                "final_status": job.status,
            })

            if will_retry:
                job.next_run = (
                    now_utc + timedelta(seconds=delay)
                ).isoformat()

        job.updated_at = now_utc.isoformat()
        # Never revive a paused/cancelled schedule or overwrite a newer claim.
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT data FROM scheduled_jobs WHERE job_id=?", (job.job_id,)).fetchone()
            if row is None:
                raise RuntimeError("Schedule removed during execution")
            current = ScheduledJob.from_dict(json.loads(row["data"]))
            if current.status in {"paused", "cancelled"} or json.dumps(current.to_dict(), sort_keys=True) != claim:
                return current
            conn.execute("UPDATE scheduled_jobs SET data=? WHERE job_id=?",
                         (json.dumps(job.to_dict()), job.job_id))
        return job
