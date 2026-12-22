"""Local SQLite store for Everyday Admin items, watchlists, and personal goals."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any
import uuid

VALID_KINDS: frozenset[str] = frozenset({
    "bill", "renewal", "delivery", "appointment", "booking",
    "deadline", "watchlist", "goal", "checklist",
})
VALID_STATUSES: frozenset[str] = frozenset({
    "needs_attention", "watching", "in_progress", "done",
})


class AdminTracker:
    """Persist personal admin items, watchlists, and goals in `data/arani_admin.db`."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS admin_items (
                    item_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '',
                    due_at TEXT NOT NULL DEFAULT '',
                    check_interval TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'needs_attention',
                    progress TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def upsert_item(
        self,
        *,
        kind: str = "bill",
        title: str,
        details: str = "",
        due_at: str = "",
        check_interval: str = "",
        status: str = "needs_attention",
        progress: str = "",
        item_id: str | None = None,
    ) -> dict[str, Any]:
        clean_kind = (kind or "bill").strip().lower()
        if clean_kind not in VALID_KINDS:
            raise ValueError(f"Unsupported admin item kind: {kind!r}")
        clean_status = (status or "needs_attention").strip().lower()
        if clean_status not in VALID_STATUSES:
            raise ValueError(f"Unsupported admin item status: {status!r}")
        clean_title = " ".join(str(title or "").split())
        if not clean_title:
            raise ValueError("title is required.")

        now = datetime.now(timezone.utc).isoformat()
        iid = (item_id or "").strip() or f"adm-{uuid.uuid4().hex[:10]}"
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM admin_items WHERE item_id = ?", (iid,)).fetchone()
            created_at = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT INTO admin_items (
                    item_id, kind, title, details, due_at, check_interval,
                    status, progress, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(item_id) DO UPDATE SET
                    kind = excluded.kind,
                    title = excluded.title,
                    details = excluded.details,
                    due_at = excluded.due_at,
                    check_interval = excluded.check_interval,
                    status = excluded.status,
                    progress = excluded.progress,
                    updated_at = excluded.updated_at
                """,
                (
                    iid, clean_kind, clean_title, str(details or "").strip(),
                    str(due_at or "").strip(), str(check_interval or "").strip(),
                    clean_status, str(progress or "").strip(), created_at, now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM admin_items WHERE item_id = ?", (iid,)).fetchone()
        return dict(row) if row else {"item_id": iid}

    def list_items(
        self,
        *,
        kind: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        safe_limit = min(max(int(limit or 50), 1), 200)
        clauses: list[str] = []
        params: list[Any] = []
        if kind:
            clauses.append("kind = ?")
            params.append(kind.strip().lower())
        if status:
            clauses.append("status = ?")
            params.append(status.strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM admin_items {where} ORDER BY CASE status WHEN 'needs_attention' THEN 0 WHEN 'in_progress' THEN 1 WHEN 'watching' THEN 2 ELSE 3 END, updated_at DESC LIMIT ?"
        params.append(safe_limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def mark_done(self, item_id: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE admin_items SET status = 'done', updated_at = ? WHERE item_id = ?",
                (now, item_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise KeyError(f"Admin item not found: {item_id}")
            row = conn.execute("SELECT * FROM admin_items WHERE item_id = ?", (item_id,)).fetchone()
        return dict(row) if row else {"item_id": item_id, "status": "done"}

    def delete_item(self, item_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM admin_items WHERE item_id = ?", (item_id,))
            conn.commit()
        return cur.rowcount > 0

    def morning_brief_lines(self, limit: int = 8) -> list[str]:
        items = [i for i in self.list_items(limit=limit) if i.get("status") != "done"]
        lines: list[str] = []
        for item in items[:limit]:
            due = f" (due {item['due_at']})" if item.get("due_at") else ""
            interval = f" [every {item['check_interval']}]" if item.get("check_interval") else ""
            lines.append(f"[{item['kind']}] {item['title']}{due}{interval}")
        return lines
