"""Arani trigger models, event-driven job activation, and command triggers."""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
import logging
import shlex
import subprocess
import threading
from typing import Any, Callable
import json
import sqlite3
import uuid
from pathlib import Path

from core.sandbox.docker_backend import DockerSandboxBackend
from core.scheduler.models import ScheduledJob

logger = logging.getLogger(__name__)


def _utc_iso():
    return datetime.now(timezone.utc).isoformat()


@dataclass
class EventTrigger:
    name: str
    event_name: str
    job_template: dict[str, Any]
    conditions: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    trigger_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    created_at: str = field(default_factory=_utc_iso)
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("trigger name must be non-empty")
        if not isinstance(self.event_name, str) or not self.event_name.strip():
            raise ValueError("event_name must be non-empty")
        if not isinstance(self.job_template, dict):
            raise ValueError("job_template must be a dictionary")
        if not isinstance(self.conditions, dict):
            raise ValueError("conditions must be a dictionary")
        if not isinstance(self.enabled, bool):
            raise ValueError("enabled must be boolean")
        if not isinstance(self.trigger_id, str) or not self.trigger_id.strip():
            raise ValueError("trigger_id must be non-empty")
        if not isinstance(self.metadata, dict):
            raise ValueError("metadata must be a dictionary")

        required = {"name", "task"}
        if not required.issubset(self.job_template):
            raise ValueError("job_template requires name and task")

        # Validate the template as a job; run_at is supplied by the event if absent.
        template = dict(self.job_template)
        if template.get("schedule_type", "once") == "once":
            template.setdefault("run_at", _utc_iso())
        ScheduledJob.from_dict(template)

    def __post_init__(self):
        self.validate()

    def to_dict(self):
        return {item.name: getattr(self, item.name) for item in fields(self)}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise ValueError("trigger data must be a dictionary")
        allowed = {item.name for item in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in allowed})


class TriggerStore:
    """Persist triggers and event deduplication records in SQLite."""

    def __init__(self, db_path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _initialize(self):
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS event_triggers (
                    trigger_id TEXT PRIMARY KEY,
                    data TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS processed_events (
                    trigger_id TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    processed_at TEXT NOT NULL,
                    PRIMARY KEY(trigger_id, event_id)
                )
            """)

    def save_trigger(self, trigger):
        trigger.validate()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO event_triggers(trigger_id, data) VALUES (?, ?)",
                (trigger.trigger_id, json.dumps(trigger.to_dict())),
            )
        return trigger.trigger_id

    def get_trigger(self, trigger_id):
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data FROM event_triggers WHERE trigger_id = ?",
                (trigger_id,),
            ).fetchone()
        return EventTrigger.from_dict(json.loads(row["data"])) if row else None

    def list_triggers(self):
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT data FROM event_triggers ORDER BY rowid"
            ).fetchall()
        return [EventTrigger.from_dict(json.loads(row["data"])) for row in rows]

    def delete_trigger(self, trigger_id):
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM event_triggers WHERE trigger_id = ?", (trigger_id,)
            )
            return cursor.rowcount > 0

    def claim_event(self, trigger_id, event_id):
        """Atomically record a trigger/event pair once. Returns False on duplicate."""
        with self._connect() as conn:
            cursor = conn.execute(
                """INSERT OR IGNORE INTO processed_events
                   (trigger_id, event_id, processed_at) VALUES (?, ?, ?)""",
                (trigger_id, event_id, _utc_iso()),
            )
            return cursor.rowcount == 1

    def unclaim_event(self, trigger_id, event_id):
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM processed_events WHERE trigger_id = ? AND event_id = ?",
                (trigger_id, event_id),
            )

    def event_was_processed(self, trigger_id, event_id):
        with self._connect() as conn:
            return conn.execute(
                "SELECT 1 FROM processed_events WHERE trigger_id = ? AND event_id = ?",
                (trigger_id, event_id),
            ).fetchone() is not None


class TriggerEngine:
    def __init__(self, trigger_store, scheduler_engine, clock=None):
        self.trigger_store = trigger_store
        self.scheduler_engine = scheduler_engine
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def _get_path(payload, dotted_path):
        current = payload
        for part in dotted_path.split("."):
            if not isinstance(current, dict) or part not in current:
                return None
            current = current[part]
        return current

    @classmethod
    def _conditions_match(cls, conditions, payload):
        return all(
            cls._get_path(payload, key) == expected
            for key, expected in conditions.items()
        )

    def register(self, trigger):
        return self.trigger_store.save_trigger(trigger)

    def publish(self, event_name, payload, event_id=None):
        if not isinstance(event_name, str) or not event_name.strip():
            raise ValueError("event_name must be non-empty")
        if not isinstance(payload, dict):
            raise ValueError("payload must be a dictionary")

        event_id = event_id or str(uuid.uuid4())
        now = self.clock()
        activated = []
        skipped = []

        for trigger in self.trigger_store.list_triggers():
            if not trigger.enabled or trigger.event_name != event_name:
                continue
            if not self._conditions_match(trigger.conditions, payload):
                skipped.append({
                    "trigger_id": trigger.trigger_id,
                    "reason": "conditions_not_matched",
                })
                continue
            if not self.trigger_store.claim_event(trigger.trigger_id, event_id):
                skipped.append({
                    "trigger_id": trigger.trigger_id,
                    "reason": "duplicate_event",
                })
                continue

            try:
                template = dict(trigger.job_template)
                template.setdefault("run_at", now.astimezone(timezone.utc).isoformat())
                if template.get("schedule_type") == "interval":
                    template.setdefault("next_run", template.get("run_at"))
                job = ScheduledJob.from_dict(template)
                job_id = self.scheduler_engine.add_job(job)
                activated.append({
                    "trigger_id": trigger.trigger_id,
                    "job_id": job_id,
                    "event_id": event_id,
                })
            except Exception:
                self.trigger_store.unclaim_event(trigger.trigger_id, event_id)
                raise

        return {
            "event_name": event_name,
            "event_id": event_id,
            "activated": activated,
            "skipped": skipped,
        }

    def enable_trigger(self, trigger_id):
        trigger = self.trigger_store.get_trigger(trigger_id)
        if trigger is None:
            return False
        trigger.enabled = True
        self.trigger_store.save_trigger(trigger)
        return True

    def disable_trigger(self, trigger_id):
        trigger = self.trigger_store.get_trigger(trigger_id)
        if trigger is None:
            return False
        trigger.enabled = False
        self.trigger_store.save_trigger(trigger)
        return True

    def remove_trigger(self, trigger_id):
        return self.trigger_store.delete_trigger(trigger_id)


class CommandTriggerRunner:
    """Run approved commands and emit on-exit or batched stdout stream triggers."""

    def __init__(self, gateway_hub: Any = None) -> None:
        self.gateway_hub = gateway_hub

    @staticmethod
    def _validate_command(command: list[str] | str, approved: bool) -> bool:
        if not approved:
            raise PermissionError("command trigger requires explicit approval (approved=True)")
        if isinstance(command, str):
            if not command.strip():
                raise ValueError("command must be non-empty")
            return True
        if isinstance(command, list) and command and all(isinstance(arg, str) for arg in command):
            return False
        raise ValueError("command must be a non-empty str or list[str]")

    def _emit(
        self,
        topic: str,
        event: dict[str, Any],
        callback: Callable[[dict[str, Any]], Any] | None,
    ) -> None:
        if callback is not None:
            try:
                callback(event)
            except Exception:
                logger.exception("Command trigger callback failed for topic %s", topic)
        if self.gateway_hub is not None:
            try:
                self.gateway_hub.fire_trigger("command", topic, event)
            except Exception:
                logger.exception("Gateway fire_trigger failed for topic %s", topic)

    def watch_on_exit(
        self,
        command: list[str] | str,
        topic: str = "command.exit",
        *,
        approved: bool = False,
        sandbox: str = "host",
        callback: Callable[[dict[str, Any]], Any] | None = None,
    ) -> threading.Thread:
        """Run *command* in a daemon thread and emit an event when it exits."""
        use_shell = self._validate_command(command, approved)
        sandbox_mode = str(sandbox or "host").lower()
        if sandbox_mode not in {"host", "docker", "auto"}:
            raise ValueError(f"sandbox must be 'host', 'docker', or 'auto', got {sandbox!r}")

        def _worker() -> None:
            backend = DockerSandboxBackend()
            run_in_docker = sandbox_mode == "docker" or (
                sandbox_mode == "auto" and backend.is_available()
            )
            if run_in_docker:
                cmd_str = command if isinstance(command, str) else shlex.join(command)
                res = backend.run(cmd_str)
                returncode = int(res.get("returncode", 1))
                stdout = str(res.get("stdout", ""))
                stderr = str(res.get("stderr", ""))
            else:
                proc = subprocess.run(
                    command,
                    shell=use_shell,
                    capture_output=True,
                    text=True,
                    errors="replace",
                )
                returncode = proc.returncode
                stdout = proc.stdout
                stderr = proc.stderr
            event = {
                "command": command,
                "topic": topic,
                "returncode": returncode,
                "stdout": stdout,
                "stderr": stderr,
                "at": _utc_iso(),
            }
            self._emit(topic, event, callback)

        thread = threading.Thread(target=_worker, name=f"cmd-exit:{topic}", daemon=True)
        thread.start()
        return thread

    def watch_stream(
        self,
        command: list[str] | str,
        topic: str = "command.stream",
        *,
        batch_lines: int = 5,
        approved: bool = False,
        callback: Callable[[dict[str, Any]], Any] | None = None,
    ) -> tuple[subprocess.Popen[str], threading.Thread]:
        """Stream stdout from *command*, batching every *batch_lines* and flushing on EOF."""
        use_shell = self._validate_command(command, approved)
        if batch_lines < 1:
            raise ValueError("batch_lines must be >= 1")

        proc = subprocess.Popen(
            command,
            shell=use_shell,
            stdout=subprocess.PIPE,
            text=True,
            errors="replace",
            bufsize=1,
        )

        def _reader() -> None:
            batch: list[str] = []
            batch_index = 0
            try:
                if proc.stdout is not None:
                    for raw_line in iter(proc.stdout.readline, ""):
                        batch.append(raw_line.rstrip("\r\n"))
                        if len(batch) >= batch_lines:
                            self._emit(
                                topic,
                                {
                                    "command": command,
                                    "topic": topic,
                                    "batch_index": batch_index,
                                    "lines": list(batch),
                                    "stdout": "\n".join(batch),
                                    "eof": False,
                                    "at": _utc_iso(),
                                },
                                callback,
                            )
                            batch_index += 1
                            batch.clear()
                    proc.stdout.close()
            finally:
                returncode = proc.wait()
                if batch:
                    self._emit(
                        topic,
                        {
                            "command": command,
                            "topic": topic,
                            "batch_index": batch_index,
                            "lines": list(batch),
                            "stdout": "\n".join(batch),
                            "eof": True,
                            "returncode": returncode,
                            "at": _utc_iso(),
                        },
                        callback,
                    )

        thread = threading.Thread(target=_reader, name=f"cmd-stream:{topic}", daemon=True)
        thread.start()
        return proc, thread
