from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.contracts import TaskArtifact, TaskCheckpoint, TaskEvent, TaskStatus


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class UISessionStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    data TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT,
                    task_id TEXT,
                    sequence INTEGER NOT NULL,
                    data TEXT NOT NULL,
                    UNIQUE(session_id, sequence)
                );
                CREATE TABLE IF NOT EXISTS checkpoints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    data TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    path TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS idempotency (
                    request_key TEXT PRIMARY KEY,
                    request_hash TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS playbooks (
                    name TEXT PRIMARY KEY,
                    data TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, sequence);
                CREATE INDEX IF NOT EXISTS idx_artifacts_task ON artifacts(task_id);
                """
            )

    def save(self, session: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(session, dict):
            raise ValueError("Session must be a dictionary.")
        sid = str(session.get("id") or "").strip()
        if not sid:
            raise ValueError("Session id is required.")
        status = str(session.get("status") or "")
        if status not in {item.value for item in TaskStatus}:
            raise ValueError(f"Invalid task status: {status}")
        now = _now()
        data = dict(session)
        data.setdefault("created_at", now)
        data.setdefault("updated_at", now)
        data.setdefault("prompt", "")
        data.setdefault("title", data["prompt"])
        data.setdefault("mode", "auto")
        data.setdefault("active_agent", None)
        data.setdefault("context_file", None)
        data.setdefault("plan", None)
        data.setdefault("assignments", [])
        data.setdefault("events", [])
        data.setdefault("messages", [])
        data.setdefault("result", None)
        data.setdefault("error", None)

        running_statuses = {"queued", "planning", "running", "verifying", "awaiting_approval"}
        if data["status"] in running_statuses:
            status_hint = data["status"]
        else:
            status_hint = data["status"]

        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions "
                "(id, data, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (
                    sid,
                    json.dumps(data, ensure_ascii=False, default=str),
                    status_hint,
                    str(data["created_at"]),
                    str(data["updated_at"]),
                ),
            )
        return data

    def get(self, session_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data, status FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        if not row:
            return None
        data = json.loads(row["data"])
        return data

    def list_recent(
        self,
        limit: int = 50,
        *,
        owner: str | None = None,
        recover_interrupted: bool = True,
    ) -> list[dict[str, Any]]:
        now = _now()
        recovered = []
        with self._connect() as conn:
            query = "SELECT id, data FROM sessions"
            params: tuple[Any, ...] = ()
            if owner is not None:
                query += " WHERE json_extract(data, '$.owner') = ?"
                params = (owner,)
            query += " ORDER BY updated_at DESC LIMIT ?"
            rows = conn.execute(
                query,
                (*params, max(1, min(limit, 500))),
            ).fetchall()
            for row in rows:
                data = json.loads(row["data"])
                if owner is not None and data.get("owner") != owner:
                    continue
                if recover_interrupted and data.get("status") in {
                    "queued", "running", "planning", "verifying", "awaiting_approval"
                }:
                    data["status"] = "interrupted"
                    data["error"] = "Interrupted running task recovered after UI restart."
                    data["updated_at"] = now
                    conn.execute(
                        "UPDATE sessions SET data = ?, status = ?, updated_at = ? WHERE id = ?",
                        (
                            json.dumps(data, ensure_ascii=False, default=str),
                            "interrupted",
                            now,
                            row["id"],
                        ),
                    )
                    event = TaskEvent(
                        task_id=row["id"],
                        session_id=row["id"],
                        type="task_interrupted",
                        payload={"reason": data["error"]},
                    )
                    seq = self._next_event_sequence(conn, row["id"])
                    event.sequence = seq
                    conn.execute(
                        "INSERT INTO events (session_id, task_id, sequence, data) VALUES (?, ?, ?, ?)",
                        (row["id"], row["id"], seq, json.dumps(event.model_dump(mode="json"))),
                    )
                    conn.execute(
                        "INSERT INTO checkpoints (task_id, sequence, data) VALUES (?, ?, ?)",
                        (
                            row["id"],
                            seq,
                            json.dumps(
                                TaskCheckpoint(
                                    task_id=row["id"],
                                    event_sequence=seq,
                                    phase="recovery",
                                    status=TaskStatus.INTERRUPTED,
                                ).model_dump(mode="json")
                            ),
                        ),
                    )
                recovered.append(data)
        return recovered

    def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        return self.list_recent(limit)

    def delete(self, session_id: str) -> bool:
        with self._connect() as conn:
            conn.execute("DELETE FROM events WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM checkpoints WHERE task_id = ?", (session_id,))
            conn.execute("DELETE FROM artifacts WHERE task_id = ?", (session_id,))
            cursor = conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            return cursor.rowcount > 0

    def _next_event_sequence(self, conn: sqlite3.Connection, session_id: str) -> int:
        row = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) AS seq FROM events WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return int(row["seq"]) + 1

    def append_event(self, event: TaskEvent) -> TaskEvent:
        event_dict = event.model_dump(mode="python")
        task_id = event.task_id or event.session_id
        if not task_id:
            raise ValueError("Task event requires task_id or session_id.")
        with self._connect() as conn:
            seq = self._next_event_sequence(conn, str(event.session_id or task_id))
            event.sequence = seq
            event_dict = event.model_dump(mode="json")
            conn.execute(
                "INSERT INTO events (session_id, task_id, sequence, data) "
                "VALUES (?, ?, ?, ?)",
                (event.session_id, task_id, seq, json.dumps(event_dict)),
            )
        return event

    def list_events(self, session_id: str, after: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT data FROM events "
                "WHERE session_id = ? AND sequence > ? "
                "ORDER BY sequence ASC LIMIT ?",
                (session_id, max(0, after), max(1, min(limit, 500))),
            ).fetchall()
        result = []
        for row in rows:
            event_data = json.loads(row["data"])
            event = TaskEvent.model_validate(event_data)
            result.append(event.to_legacy_dict())
        return result

    def append_checkpoint(self, checkpoint: TaskCheckpoint) -> TaskCheckpoint:
        with self._connect() as conn:
            checkpoint.sequence = int(
                conn.execute(
                    "SELECT COALESCE(MAX(sequence), 0) FROM checkpoints "
                    "WHERE task_id = ?",
                    (checkpoint.task_id,),
                ).fetchone()[0]
            ) + 1
            conn.execute(
                "INSERT INTO checkpoints (task_id, sequence, data) VALUES (?, ?, ?)",
                (
                    checkpoint.task_id,
                    checkpoint.sequence,
                    json.dumps(checkpoint.model_dump(mode="json")),
                ),
            )
        return checkpoint

    def list_checkpoints(self, task_id: str, limit: int = 50) -> list[TaskCheckpoint]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT data FROM checkpoints WHERE task_id = ? "
                "ORDER BY sequence ASC LIMIT ?",
                (task_id, max(1, min(limit, 500))),
            ).fetchall()
        return [TaskCheckpoint.model_validate(json.loads(row["data"])) for row in rows]

    def register_artifact(self, artifact: TaskArtifact) -> TaskArtifact:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO artifacts "
                "(artifact_id, task_id, path, tool, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    artifact.artifact_id,
                    artifact.task_id,
                    artifact.path,
                    artifact.tool,
                    artifact.created_at.isoformat(),
                ),
            )
        return artifact

    def list_artifacts(self, task_id: str | None = None) -> list[TaskArtifact]:
        with self._connect() as conn:
            if task_id:
                rows = conn.execute(
                    "SELECT * FROM artifacts WHERE task_id = ? ORDER BY created_at DESC",
                    (task_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM artifacts ORDER BY created_at DESC"
                ).fetchall()
        artifacts = []
        for row in rows:
            path = Path(str(row["path"]))
            if ".." in path.parts or path.is_absolute():
                continue
            artifacts.append(TaskArtifact(
                artifact_id=row["artifact_id"],
                task_id=row["task_id"],
                path=row["path"],
                tool=row["tool"],
                created_at=row["created_at"],
            ))
        return artifacts

    def get_artifact(self, artifact_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM artifacts WHERE artifact_id = ?", (artifact_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_idempotency(self, request_key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM idempotency WHERE request_key = ?", (request_key,)
            ).fetchone()
        return dict(row) if row else None

    def save_idempotency(self, request_key: str, request_hash: str, task_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO idempotency "
                "(request_key, request_hash, task_id, created_at) VALUES (?, ?, ?, ?)",
                (request_key, request_hash, task_id, _now()),
            )

    def record_approval_request(self, approval_id: str, kind: str, at: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO approvals "
                "(approval_id, kind, status, at) VALUES (?, ?, 'pending', ?)",
                (approval_id, kind, at or _now()),
            )

    def resolve_approval(self, approval_id: str, status: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE approvals SET status = ? WHERE approval_id = ? "
                "AND status = 'pending'",
                (status, approval_id),
            )
            if cursor.rowcount > 0:
                return True
            row = conn.execute(
                "SELECT approval_id FROM approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
            if row:
                return False
            conn.execute(
                "INSERT INTO approvals (approval_id, kind, status, at) "
                "VALUES (?, 'recovery', ?, ?)",
                (approval_id, status, _now()),
            )
            return True

    def recover_orphaned_approvals(self) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE approvals SET status = 'interrupted' WHERE status = 'pending'"
            )
            return cursor.rowcount

    def list_approval_history(self, limit: int = 100) -> list[dict[str, Any]]:
        self.recover_orphaned_approvals()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM approvals ORDER BY at DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_playbook(self, name: str, data: dict[str, Any]) -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO playbooks (name, data, created_at) "
                "VALUES (?, ?, ?)",
                (name, json.dumps(data, ensure_ascii=False), _now()),
            )
        return {"name": name, **data}

    def list_playbooks(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT name, data, created_at FROM playbooks ORDER BY created_at DESC"
            ).fetchall()
        return [
            {"name": row["name"], **json.loads(row["data"]), "created_at": row["created_at"]}
            for row in rows
        ]
