"""
Arani Memory Models
Structured records for persistent agent memory.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class MemoryRecord:
    content: str
    category: str = "general"
    project: str | None = None
    importance: int = 3
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    memory_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "content": self.content,
            "category": self.category,
            "project": self.project,
            "importance": self.importance,
            "tags": self.tags,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }


@dataclass
class SessionRecord:
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    task: str = ""
    status: str = "running"
    started_at: str = field(default_factory=utc_now)
    ended_at: str | None = None
    summary: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskRecord:
    task_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str | None = None
    description: str = ""
    status: str = "pending"
    result: str = ""
    created_at: str = field(default_factory=utc_now)
    completed_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecutionEvent:
    session_id: str
    action: str
    arguments: dict[str, Any] = field(default_factory=dict)
    status: str = "attempted"
    result: str = ""
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = field(default_factory=utc_now)