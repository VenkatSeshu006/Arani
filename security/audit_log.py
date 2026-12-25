"""Tamper-evident SQLite security audit log with Merkle hash chaining.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


def _compute_hash(prev_hash: str, timestamp: float, event_type: str, payload_json: str, action: str) -> str:
    raw = f"{prev_hash}|{timestamp:.6f}|{event_type}|{payload_json}|{action}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AuditLog:
    """Append-only SQLite security log with SHA-256 hash chaining."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._lock = threading.RLock()
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=30.0)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS security_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                action_taken TEXT NOT NULL,
                prev_hash TEXT NOT NULL,
                row_hash TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def log(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        action_taken: str = "log",
        timestamp: float | None = None,
    ) -> str:
        with self._lock:
            row = self._conn.execute("SELECT row_hash FROM security_events ORDER BY id DESC LIMIT 1").fetchone()
            prev_hash = row[0] if row else "GENESIS"
            ts = time.time() if timestamp is None else float(timestamp)
            payload_json = json.dumps(payload or {}, sort_keys=True, default=str)
            row_hash = _compute_hash(prev_hash, ts, event_type, payload_json, action_taken)
            self._conn.execute(
                """
                INSERT INTO security_events (timestamp, event_type, payload_json, action_taken, prev_hash, row_hash)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ts, event_type, payload_json, action_taken, prev_hash, row_hash),
            )
            self._conn.commit()
            return row_hash

    def verify_chain(self) -> tuple[bool, int | None]:
        """Verify every row hash and link; returns `(True, None)` or `(False, bad_row_id)`."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, timestamp, event_type, payload_json, action_taken, prev_hash, row_hash "
                "FROM security_events ORDER BY id ASC"
            ).fetchall()
        expected_prev = "GENESIS"
        for row_id, ts, event_type, payload_json, action_taken, prev_hash, row_hash in rows:
            if prev_hash != expected_prev:
                return False, row_id
            computed = _compute_hash(prev_hash, ts, event_type, payload_json, action_taken)
            if row_hash != computed:
                return False, row_id
            expected_prev = row_hash
        return True, None

    def close(self) -> None:
        with self._lock:
            self._conn.close()
