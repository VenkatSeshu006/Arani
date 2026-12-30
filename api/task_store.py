"""Task storage and management with event streaming and cancellation support."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import threading
from typing import Any, Optional
import uuid

from api.schemas import TaskEventPayload, TaskMessage, TaskResponse
from core.contracts import TaskContract, TaskEvent, TaskStatus


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Task:
    """In-memory task state."""

    id: str
    prompt: str
    status: str
    created_at: datetime
    updated_at: datetime
    result: Optional[Any] = None
    error: Optional[str] = None
    messages: list[TaskMessage] = None
    events: list[TaskEventPayload] = None

    def __post_init__(self):
        if self.messages is None:
            self.messages = []
        if self.events is None:
            self.events = []

    def to_response(self) -> TaskResponse:
        """Convert to API response."""
        return TaskResponse(
            id=self.id,
            prompt=self.prompt,
            status=self.status,
            result=self.result,
            error=self.error,
            messages=self.messages,
            events=self.events,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


class TaskSignal(threading.Event):
    """Carry additional instructions to the next cooperating agent turn."""
    def __init__(self):
        super().__init__()
        from queue import Queue
        self.instructions = Queue(maxsize=8)

    def drain(self):
        from queue import Empty
        while not self.is_set():
            try:
                yield self.instructions.get_nowait()
            except Empty:
                break


class TaskStore:
    """Thread-safe task storage with asyncio event subscription and cancellation."""

    FINAL_STATUSES = {
        "completed",
        "partial",
        "failed",
        "planning_failed",
        "needs_review",
        "unsupported",
        "interrupted",
        "partially_completed",
        "answered",
        "escalated",
    }
    TERMINAL_STATUSES = FINAL_STATUSES | {"cancelled"}

    def __init__(self, persistence: Any | None = None):
        self.tasks: dict[str, Task] = {}
        self.subscribers: dict[str, set[asyncio.Queue]] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self.lock = asyncio.Lock()
        self.persistence = persistence
        if self.persistence is not None:
            self._restore_tasks()

    def _saved_events(self, task_id):
        after = 0
        while True:
            batch = self.persistence.list_events(task_id, after=after, limit=500)
            yield from batch
            if len(batch) < 500:
                return
            last = batch[-1]["sequence"]
            if last <= after:
                raise ValueError("Invalid event cursor")
            after = last

    def _restore_tasks(self) -> None:
        """Restore persisted tasks and mark interrupted work as terminal for the API."""
        for data in self.persistence.list_recent(limit=500, owner="api"):
            task_id = str(data["id"])
            created_at = datetime.fromisoformat(str(data["created_at"]))
            updated_at = datetime.fromisoformat(str(data["updated_at"]))
            messages = [
                TaskMessage.model_validate(item)
                for item in data.get("messages", [])
                if isinstance(item, dict)
            ]
            events = []
            for item in self._saved_events(task_id):
                timestamp_value = item.get("timestamp") or item.get("at")
                if not timestamp_value:
                    continue
                event_data = item.get("payload")
                if not isinstance(event_data, dict):
                    event_data = {
                        key: value
                        for key, value in item.items()
                        if key not in {
                            "event_id", "timestamp", "at", "session_id", "task_id",
                            "source", "type", "sequence", "payload",
                        }
                    }
                events.append(TaskEventPayload(
                    type=str(item.get("type", "progress")),
                    timestamp=datetime.fromisoformat(str(timestamp_value)),
                    data=event_data,
                ))
            task = Task(
                id=task_id,
                prompt=str(data.get("prompt") or data.get("objective") or ""),
                status=str(data["status"]),
                created_at=created_at,
                updated_at=updated_at,
                result=data.get("result"),
                error=data.get("error"),
                messages=messages,
                events=events,
            )
            self.tasks[task_id] = task
            self._cancel_events[task_id] = TaskSignal()

    def _persist_task(self, task: Task) -> None:
        if self.persistence is None:
            return
        contract = TaskContract(
            id=task.id,
            objective=task.prompt,
            status=TaskStatus(task.status),
            inputs={"prompt": task.prompt},
            outputs={"result": task.result} if task.result is not None else {},
            created_at=task.created_at,
            updated_at=task.updated_at,
        )
        self.persistence.save({
            **contract.model_dump(mode="json"),
            "id": task.id,
            "owner": "api",
            "prompt": task.prompt,
            "title": task.prompt,
            "mode": "auto",
            "status": task.status,
            "created_at": task.created_at.isoformat(),
            "updated_at": task.updated_at.isoformat(),
            "messages": [message.model_dump(mode="json") for message in task.messages],
            "events": [event.model_dump(mode="json") for event in task.events],
            "result": task.result,
            "error": task.error,
        })

    async def create(self, prompt: str) -> str:
        """Create a new task and return its ID."""
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Task prompt must be non-empty text.")
        task_id = str(uuid.uuid4())
        now = _utc_now()
        async with self.lock:
            self.tasks[task_id] = Task(
                id=task_id,
                prompt=prompt,
                status="queued",
                created_at=now,
                updated_at=now,
            )
            self._cancel_events[task_id] = TaskSignal()
            self._persist_task(self.tasks[task_id])
        return task_id

    async def get(self, task_id: str) -> Optional[Task]:
        """Retrieve task by ID."""
        async with self.lock:
            return self.tasks.get(task_id)

    def get_cancel_event(self, task_id: str) -> Optional[threading.Event]:
        return self._cancel_events.get(task_id)

    async def reopen_plan(self, task_id: str) -> bool:
        async with self.lock:
            task = self.tasks.get(task_id)
            if not task or task.status not in {"cancelled", "interrupted", "needs_review", "failed"}:
                return False
            task.status = "queued"
            task.result = task.error = None
            task.updated_at = _utc_now()
            self._cancel_events[task_id] = TaskSignal()
            self._persist_task(task)
            return True

    async def request_cancel(self, task_id: str) -> bool:
        """Signal cooperative cancellation and mark queued/running task as cancelled."""
        async with self.lock:
            task = self.tasks.get(task_id)
            if task is None:
                return False
            if task.status in self.TERMINAL_STATUSES:
                return False
            cancel_evt = self._cancel_events.get(task_id)
            if cancel_evt is not None:
                cancel_evt.set()
            task.status = "cancelled"
            task.updated_at = _utc_now()
        await self.add_event(task_id, "task_cancelled", {"reason": "Cancelled via API."})
        return True

    async def list_tasks(self, limit: int = 20, offset: int = 0) -> tuple[list[Task], int]:
        """List tasks with pagination."""
        async with self.lock:
            all_tasks = sorted(
                self.tasks.values(),
                key=lambda t: t.created_at,
                reverse=True,
            )
            total = len(all_tasks)
            return all_tasks[offset : offset + limit], total

    async def update_status(self, task_id: str, status: str) -> bool:
        """Update a live task without reviving any terminal task status."""
        TaskStatus(status)
        async with self.lock:
            task = self.tasks.get(task_id)
            if task is None:
                return False
            if task.status in self.TERMINAL_STATUSES and status != task.status:
                return False
            task.status = status
            task.updated_at = _utc_now()
            self._persist_task(task)
            return True

    async def add_message(self, task_id: str, role: str, content: str) -> bool:
        """Add a message to task conversation."""
        async with self.lock:
            if task_id not in self.tasks:
                return False
            now = _utc_now()
            self.tasks[task_id].messages.append(
                TaskMessage(role=role, content=content, at=now.isoformat())
            )
            self.tasks[task_id].updated_at = now
            self._persist_task(self.tasks[task_id])
            return True

    async def add_event(self, task_id: str, event_type: str, data: dict[str, Any]) -> bool:
        """Publish an event to task subscribers."""
        async with self.lock:
            if task_id not in self.tasks:
                return False
            now = _utc_now()
            event = TaskEventPayload(
                type=event_type,
                timestamp=now,
                data=data,
            )
            self.tasks[task_id].events.append(event)
            self.tasks[task_id].updated_at = now
            self._persist_task(self.tasks[task_id])

            if self.persistence is not None:
                durable_event = TaskEvent(
                    session_id=task_id,
                    task_id=task_id,
                    type=event_type,
                    payload=data,
                    timestamp=now,
                )
                self.persistence.append_event(durable_event)

        await self._notify_subscribers(task_id, event)
        return True

    async def set_result(
        self,
        task_id: str,
        result: Any,
        error: Optional[str] = None,
        status: str = "completed",
    ) -> bool:
        """Store the final outcome without reviving a task that was cancelled."""
        if status not in self.FINAL_STATUSES:
            raise ValueError(
                f"Invalid final task status '{status}'. "
                f"Valid statuses: {sorted(self.FINAL_STATUSES)}"
            )

        async with self.lock:
            if task_id not in self.tasks:
                return False
            task = self.tasks[task_id]
            if task.status == "cancelled":
                return False
            task.status = "failed" if error and status == "completed" else status
            task.result = result
            task.error = error
            task.updated_at = _utc_now()
            self._persist_task(task)
        return True

    async def subscribe(self, task_id: str) -> asyncio.Queue:
        """Subscribe to task events (Server-Sent Events)."""
        queue: asyncio.Queue = asyncio.Queue()
        if task_id not in self.subscribers:
            self.subscribers[task_id] = set()
        self.subscribers[task_id].add(queue)
        return queue

    async def unsubscribe(self, task_id: str, queue: asyncio.Queue) -> None:
        """Unsubscribe from task events."""
        if task_id in self.subscribers:
            self.subscribers[task_id].discard(queue)

    async def _notify_subscribers(self, task_id: str, event: TaskEventPayload) -> None:
        """Notify all subscribers of an event."""
        if task_id not in self.subscribers:
            return

        event_data = {
            "type": event.type,
            "timestamp": event.timestamp.isoformat(),
            "data": event.data,
        }

        dead_queues = []
        for queue in self.subscribers[task_id]:
            try:
                queue.put_nowait(event_data)
            except asyncio.QueueFull:
                dead_queues.append(queue)

        for queue in dead_queues:
            self.subscribers[task_id].discard(queue)
