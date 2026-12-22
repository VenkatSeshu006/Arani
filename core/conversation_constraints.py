"""Conversation-scoped and explicitly saved response constraints."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
import threading


_SENSITIVE_VALUE_RE = re.compile(
    r"(?i)(?:api[_ -]?key|password|passwd|secret|access[_ -]?token|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----)\s*[:=]\s*\S+"
)


class ConversationConstraintLedger:
    """Keep transient constraints in memory and saved constraints in local SQLite."""

    def __init__(self, database_path):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._threads: OrderedDict[str, list[str]] = OrderedDict()
        self._history: OrderedDict[str, list[dict[str, str]]] = OrderedDict()
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS response_constraints (
                    constraint_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_conv_messages_thread ON conversation_messages(thread_id, id)"
            )

    @staticmethod
    def _normalize(content: str) -> str:
        if not isinstance(content, str):
            raise TypeError("Constraint content must be a string.")
        clean = " ".join(content.split())
        if not clean or len(clean) > 240:
            raise ValueError("Constraint content must contain 1 to 240 characters.")
        if _SENSITIVE_VALUE_RE.search(clean):
            raise ValueError("Credential-like values cannot be saved as response constraints.")
        return clean

    def add_conversation(self, thread_id: str | None, content: str) -> None:
        if not thread_id:
            return
        clean = self._normalize(content)
        with self._lock:
            constraints = self._threads.setdefault(thread_id, [])
            if clean.casefold() not in {item.casefold() for item in constraints}:
                constraints.append(clean)
                del constraints[:-32]
            self._threads.move_to_end(thread_id)
            while len(self._threads) > 128:
                self._threads.popitem(last=False)

    def for_conversation(self, thread_id: str | None) -> list[str]:
        with self._lock:
            local = list(self._threads.get(thread_id, [])) if thread_id else []
            if thread_id and thread_id in self._threads:
                self._threads.move_to_end(thread_id)
        return local + [item["content"] for item in self.list_saved()]

    def append_message(self, thread_id: str | None, role: str, content: str) -> None:
        if not thread_id:
            return
        if role not in {"user", "assistant"}:
            raise ValueError("Conversation history role must be user or assistant.")
        clean = " ".join(str(content or "").split())[:2000]
        if not clean:
            return
        with self._lock:
            messages = self._history.setdefault(thread_id, [])
            messages.append({"role": role, "content": clean})
            del messages[:-200]
            self._history.move_to_end(thread_id)
            while len(self._history) > 128:
                self._history.popitem(last=False)
            with sqlite3.connect(self.database_path) as connection:
                connection.execute(
                    "INSERT INTO conversation_messages (thread_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                    (thread_id, role, clean, datetime.now(timezone.utc).isoformat()),
                )

    def conversation_history(self, thread_id: str | None, limit: int | None = 100) -> list[dict[str, str]]:
        if not thread_id:
            return []
        with self._lock:
            with sqlite3.connect(self.database_path) as connection:
                if limit is None:
                    rows = connection.execute(
                        "SELECT role, content FROM conversation_messages WHERE thread_id = ? ORDER BY id ASC",
                        (thread_id,),
                    ).fetchall()
                else:
                    rows = connection.execute(
                        "SELECT role, content FROM ("
                        "SELECT id, role, content FROM conversation_messages WHERE thread_id = ? ORDER BY id DESC LIMIT ?"
                        ") ORDER BY id ASC",
                        (thread_id, int(limit)),
                    ).fetchall()
            if rows:
                return [{"role": r, "content": c} for r, c in rows]
            history = [dict(item) for item in self._history.get(thread_id, [])]
            if thread_id in self._history:
                self._history.move_to_end(thread_id)
            return history

    def save(self, content: str) -> dict:
        clean = self._normalize(content)
        created_at = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.database_path) as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO response_constraints (content, created_at)
                VALUES (?, ?)
                """,
                (clean, created_at),
            )
            row = connection.execute(
                "SELECT constraint_id, content FROM response_constraints WHERE content = ?",
                (clean,),
            ).fetchone()
        if row is None:
            raise RuntimeError("Could not save response constraint.")
        return {"id": row[0], "content": row[1]}

    def list_saved(self) -> list[dict]:
        with sqlite3.connect(self.database_path) as connection:
            rows = connection.execute(
                """
                SELECT constraint_id, content, created_at
                FROM response_constraints ORDER BY constraint_id DESC LIMIT 100
                """
            ).fetchall()
        return [
            {"id": row[0], "content": row[1], "created_at": row[2]}
            for row in rows
        ]

    def remove_saved(self, constraint_id: int) -> bool:
        if isinstance(constraint_id, bool) or not isinstance(constraint_id, int):
            raise TypeError("constraint_id must be an integer.")
        with sqlite3.connect(self.database_path) as connection:
            cursor = connection.execute(
                "DELETE FROM response_constraints WHERE constraint_id = ?",
                (constraint_id,),
            )
        return cursor.rowcount > 0
