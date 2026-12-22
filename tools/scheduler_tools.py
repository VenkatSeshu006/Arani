"""User-facing controls for Arani's persistent scheduled tasks."""

from datetime import datetime, timezone

from core.task_delegator import ACTION_CAPABILITY_MAP
from core.scheduler.models import ScheduledJob


class SchedulerTools:
    def __init__(self, engine):
        self.engine = engine

    def manage_scheduled_task(
        self,
        operation: str,
        job_id: str | None = None,
        name: str | None = None,
        task: str | None = None,
        action: str | None = None,
        schedule_type: str = "once",
        run_at: str | None = None,
        interval_seconds: int | None = None,
        max_attempts: int = 3,
        approval_expires_at: str | None = None,
    ):
        operation = (operation or "").strip().lower()
        if operation == "create":
            action = action.strip().lower() if isinstance(action, str) else ""
            if action not in ACTION_CAPABILITY_MAP:
                raise ValueError(
                    "action must be one of: "
                    + ", ".join(sorted(ACTION_CAPABILITY_MAP))
                )
            if schedule_type == "interval" and not run_at:
                raise ValueError(
                    "run_at is required for the first execution of an interval task"
                )
            job = ScheduledJob(
                name=name,
                task=task,
                schedule_type=schedule_type,
                run_at=run_at,
                interval_seconds=interval_seconds,
                max_attempts=max_attempts,
                metadata={"action": action},
            )
            first_run = datetime.fromisoformat(
                job.run_at.replace("Z", "+00:00")
            ).astimezone(timezone.utc)
            if approval_expires_at is not None:
                deadline = datetime.fromisoformat(approval_expires_at.replace("Z", "+00:00"))
                if deadline.tzinfo is None or deadline <= first_run:
                    raise ValueError("approval_expires_at needs a timezone and must follow the first run")
                job.metadata["approval_expires_at"] = deadline.isoformat()
            if first_run <= datetime.now(timezone.utc):
                raise ValueError("run_at must be in the future")
            self.engine.add_job(job)
            return {
                "operation": operation,
                "job_id": job.job_id,
                "name": job.name,
                "schedule_type": job.schedule_type,
                "next_run": job.next_run,
                "status": job.status,
            }

        if operation == "list":
            return [
                {
                    "job_id": job.job_id,
                    "name": job.name,
                    "task": job.task,
                    "schedule_type": job.schedule_type,
                    "run_at": job.run_at,
                    "interval_seconds": job.interval_seconds,
                    "next_run": job.next_run,
                    "status": job.status,
                    "enabled": job.enabled,
                    "last_error": job.last_error,
                }
                for job in self.engine.store.list_jobs()
            ]

        if operation not in {"pause", "resume", "cancel", "retry"}:
            raise ValueError("operation must be create, list, pause, resume, cancel, or retry")
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError(f"job_id is required for {operation}")

        if operation == "retry":
            job = self.engine.requeue_failed_job(job_id)
            if job is None:
                raise ValueError(
                    f"Cannot retry scheduled task: {job_id}; only failed jobs can be retried"
                )
            return {
                "operation": operation,
                "job_id": job_id,
                "status": job.status,
                "next_run": job.next_run,
            }

        changed = getattr(self.engine, f"{operation}_job")(job_id)
        job = self.engine.store.get_job(job_id)
        if not changed or job is None:
            raise ValueError(f"Cannot {operation} scheduled task: {job_id}")
        return {"operation": operation, "job_id": job_id, "status": job.status}
