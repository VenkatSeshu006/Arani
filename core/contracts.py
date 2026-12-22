"""Shared Pydantic contracts for Arani execution events."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field


class TaskStatus(str, Enum):
    CREATED = "created"
    QUEUED = "queued"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"
    PARTIALLY_COMPLETED = "partially_completed"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"
    NEEDS_REVIEW = "needs_review"
    PLANNING_FAILED = "planning_failed"
    PENDING = "pending"
    ANSWERED = "answered"
    NEEDS_INPUT = "needs_input"
    AWAITING_SIGNOFF = "awaiting_signoff"
    PAUSED = "paused"
    ESCALATED = "escalated"


class TaskContract(BaseModel):
    """Validated task state shared across persistence and API boundaries."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    session_id: str | None = None
    objective: str = Field(min_length=1)
    status: TaskStatus
    priority: str = "normal"
    plan: dict[str, Any] | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    permissions: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TaskEvent(BaseModel):
    """Durable event emitted while a task executes."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    session_id: str | None = None
    task_id: str | None = None
    source: str = "arani.ui"
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    sequence: int | None = None

    @classmethod
    def from_legacy(
        cls,
        event: dict[str, Any],
        *,
        session_id: str | None,
        task_id: str | None,
    ) -> "TaskEvent":
        """Normalize the existing flat event shape without dropping its data."""
        payload = dict(event)
        event_type = payload.pop("type", None)
        timestamp = payload.pop("timestamp", payload.pop("at", None))
        event_id = payload.pop("event_id", None)
        source = payload.pop("source", "arani.ui")
        payload.pop("session_id", None)
        payload.pop("task_id", None)
        nested_payload = payload.pop("payload", None)
        if isinstance(nested_payload, dict):
            payload = {**nested_payload, **payload}
        return cls(
            event_id=event_id or str(uuid.uuid4()),
            timestamp=timestamp or datetime.now(timezone.utc),
            session_id=session_id,
            task_id=task_id,
            source=source,
            type=event_type,
            payload=payload,
        )

    def to_legacy_dict(self) -> dict[str, Any]:
        """Return the standard envelope plus the flat fields used by the UI."""
        event = self.model_dump(mode="json", exclude_none=True)
        return {
            **self.payload,
            **event,
            "at": event["timestamp"],
        }


class TaskArtifact(BaseModel):
    """Metadata for a file produced by a task."""

    model_config = ConfigDict(extra="forbid")

    artifact_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = Field(min_length=1)
    path: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TaskCheckpoint(BaseModel):
    """Durable task progress snapshot tied to an ordered execution event."""

    model_config = ConfigDict(extra="forbid")

    checkpoint_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_id: str = Field(min_length=1)
    event_sequence: int = Field(ge=1)
    phase: str = Field(min_length=1)
    status: TaskStatus
    state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sequence: int | None = Field(default=None, ge=1)
