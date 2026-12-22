"""Durable SQLite multi-agent Kanban board for Arani."""

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path


VALID_COLUMNS = ("backlog", "in_progress", "review", "done", "blocked")


class KanbanBoard:
    """SQLite-backed task board for coordinating specialist agents."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=10.0)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS kanban_cards (
                    card_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'backlog',
                    assignee TEXT NOT NULL DEFAULT '',
                    depends_on TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)

    def create_card(
        self,
        title: str,
        description: str = "",
        assignee: str = "",
        depends_on: list[str] | None = None,
    ) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        card_id = f"card_{uuid.uuid4().hex[:8]}"
        deps = ",".join(depends_on or [])
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO kanban_cards (card_id, title, description, status, assignee, depends_on, created_at, updated_at) "
                "VALUES (?, ?, ?, 'backlog', ?, ?, ?, ?)",
                (card_id, title, description, assignee, deps, now, now),
            )
        return self.get_card(card_id)

    def move_card(self, card_id: str, status: str) -> dict | None:
        if status not in VALID_COLUMNS:
            raise ValueError(f"Invalid Kanban status '{status}'; expected one of {VALID_COLUMNS}")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE kanban_cards SET status = ?, updated_at = ? WHERE card_id = ?",
                (status, now, card_id),
            )
        return self.get_card(card_id)

    def assign_agent(self, card_id: str, assignee: str) -> dict | None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE kanban_cards SET assignee = ?, updated_at = ? WHERE card_id = ?",
                (assignee, now, card_id),
            )
        return self.get_card(card_id)

    def get_card(self, card_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT card_id, title, description, status, assignee, depends_on, created_at, updated_at "
                "FROM kanban_cards WHERE card_id = ?",
                (card_id,),
            ).fetchone()
        if not row:
            return None
        return self._row_to_dict(row)

    def list_cards(self, status: str | None = None) -> list[dict]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT card_id, title, description, status, assignee, depends_on, created_at, updated_at "
                    "FROM kanban_cards WHERE status = ? ORDER BY created_at ASC",
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT card_id, title, description, status, assignee, depends_on, created_at, updated_at "
                    "FROM kanban_cards ORDER BY created_at ASC"
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    @staticmethod
    def _row_to_dict(row: tuple) -> dict:
        return {
            "card_id": row[0],
            "title": row[1],
            "description": row[2],
            "status": row[3],
            "assignee": row[4],
            "depends_on": [d for d in row[5].split(",") if d],
            "created_at": row[6],
            "updated_at": row[7],
        }
