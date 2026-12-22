"""
Arani Scheduler Models
Core job definitions, validation, and serialization.
"""

from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from typing import Any
import uuid


VALID_SCHEDULE_TYPES = {"once", "interval", "cron"}
VALID_STATUSES = {
    "pending",
    "running",
    "completed",
    "failed",
    "cancelled",
    "paused",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _validate_datetime(value: str | None, field_name: str, required: bool = False) -> None:
    if value is None:
        if required:
            raise ValueError(f"{field_name} is required")
        return

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty ISO datetime string")

    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        raise ValueError(f"{field_name} must be a valid ISO datetime") from None

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field_name} must include timezone information")


@dataclass
class ScheduledJob:
    """A validated, serializable scheduled task definition."""

    name: str
    task: str
    schedule_type: str = "once"

    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    run_at: str | None = None
    interval_seconds: int | None = None
    cron_expression: str | None = None
    timezone: str = "UTC"

    status: str = "pending"
    enabled: bool = True

    attempts: int = 0
    max_attempts: int = 3

    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    next_run: str | None = None
    last_run: str | None = None

    last_result: str | None = None
    last_error: str | None = None

    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        if not isinstance(self.job_id, str) or not self.job_id.strip():
            raise ValueError("job_id must be a non-empty string")

        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("name must be a non-empty string")

        if not isinstance(self.task, str) or not self.task.strip():
            raise ValueError("task must be a non-empty string")

        if self.schedule_type not in VALID_SCHEDULE_TYPES:
            raise ValueError(
                f"schedule_type must be one of {sorted(VALID_SCHEDULE_TYPES)}"
            )

        if self.status not in VALID_STATUSES:
            raise ValueError(f"status must be one of {sorted(VALID_STATUSES)}")

        if not isinstance(self.enabled, bool):
            raise ValueError("enabled must be a boolean")

        if not isinstance(self.timezone, str) or not self.timezone.strip():
            raise ValueError("timezone must be a non-empty string")

        if (
            not isinstance(self.attempts, int)
            or isinstance(self.attempts, bool)
            or self.attempts < 0
        ):
            raise ValueError("attempts must be a non-negative integer")

        if (
            not isinstance(self.max_attempts, int)
            or isinstance(self.max_attempts, bool)
            or self.max_attempts < 0
        ):
            raise ValueError("max_attempts must be a non-negative integer")

        if self.schedule_type == "once":
            _validate_datetime(self.run_at, "run_at", required=True)
            if self.interval_seconds is not None:
                raise ValueError("once jobs cannot have interval_seconds")

        elif self.schedule_type == "interval":
            if (
                not isinstance(self.interval_seconds, int)
                or isinstance(self.interval_seconds, bool)
                or self.interval_seconds <= 0
            ):
                raise ValueError("interval_seconds must be a positive integer")

            _validate_datetime(self.run_at, "run_at")

        elif self.schedule_type == "cron":
            from croniter import croniter
            if not isinstance(self.cron_expression, str) or not self.cron_expression.strip():
                raise ValueError("cron_expression is required for cron jobs")
            if not croniter.is_valid(self.cron_expression.strip()):
                raise ValueError(f"Invalid cron_expression: {self.cron_expression!r}")
            _validate_datetime(self.run_at, "run_at")

        _validate_datetime(self.created_at, "created_at", required=True)
        _validate_datetime(self.updated_at, "updated_at", required=True)
        _validate_datetime(self.next_run, "next_run")
        _validate_datetime(self.last_run, "last_run")

        if not isinstance(self.metadata, dict):
            raise ValueError("metadata must be a dictionary")

    def to_dict(self) -> dict[str, Any]:
        """Convert the job into a JSON-compatible dictionary."""
        return {
            item.name: getattr(self, item.name)
            for item in fields(self)
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ScheduledJob":
        """Create a job from a serialized dictionary."""
        if not isinstance(data, dict):
            raise ValueError("data must be a dictionary")

        allowed = {item.name for item in fields(cls)}
        filtered = {key: value for key, value in data.items() if key in allowed}
        return cls(**filtered)

    def update_status(self, status: str) -> None:
        """Update the job status and timestamp."""
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        self.status = status
        self.updated_at = utc_now()

    def disable(self) -> None:
        self.enabled = False
        self.updated_at = utc_now()

    def enable(self) -> None:
        self.enabled = True
        self.updated_at = utc_now()
