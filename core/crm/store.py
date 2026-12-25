"""Durable SQLite + FTS5 CRM store for contacts, deals, and activities."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
import uuid

VALID_DEAL_STAGES: tuple[str, ...] = (
    "lead",
    "qualified",
    "proposal",
    "negotiation",
    "won",
    "lost",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class CRMStore:
    """SQLite-backed CRM with FTS5 search over contacts and activities."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS contacts (
                    contact_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL DEFAULT '',
                    company TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT '',
                    channel TEXT NOT NULL DEFAULT '',
                    handle TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'manual',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS deals (
                    deal_id TEXT PRIMARY KEY,
                    contact_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'lead',
                    value REAL NOT NULL DEFAULT 0.0,
                    currency TEXT NOT NULL DEFAULT 'INR',
                    next_follow_up_at TEXT NOT NULL DEFAULT '',
                    owner_note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (contact_id) REFERENCES contacts(contact_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS activities (
                    activity_id TEXT PRIMARY KEY,
                    contact_id TEXT NOT NULL,
                    deal_id TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'note',
                    direction TEXT NOT NULL DEFAULT 'outbound',
                    summary TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (contact_id) REFERENCES contacts(contact_id) ON DELETE CASCADE
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS crm_fts USING fts5(
                    entity_type UNINDEXED,
                    entity_id UNINDEXED,
                    body
                );
                """
            )

    @staticmethod
    def _row_to_contact(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        except json.JSONDecodeError:
            d["tags"] = []
        return d

    @staticmethod
    def _index_fts(conn: sqlite3.Connection, entity_type: str, entity_id: str, body: str) -> None:
        conn.execute(
            "DELETE FROM crm_fts WHERE entity_type = ? AND entity_id = ?",
            (entity_type, entity_id),
        )
        conn.execute(
            "INSERT INTO crm_fts (entity_type, entity_id, body) VALUES (?, ?, ?)",
            (entity_type, entity_id, body),
        )

    def upsert_contact(
        self,
        name: str,
        *,
        contact_id: str | None = None,
        email: str | None = None,
        phone: str | None = None,
        company: str | None = None,
        role: str | None = None,
        channel: str | None = None,
        handle: str | None = None,
        source: str | None = None,
        tags: list[str] | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Contact name is required.")
        now = _utc_now()
        clean_email = str(email or "").strip()
        clean_ch = str(channel or "").strip().lower()
        clean_handle = str(handle or "").strip()

        with self._connect() as conn:
            existing = None
            if contact_id:
                existing = conn.execute(
                    "SELECT * FROM contacts WHERE contact_id = ?", (contact_id,)
                ).fetchone()
            if existing is None and clean_email:
                existing = conn.execute(
                    "SELECT * FROM contacts WHERE lower(email) = lower(?)", (clean_email,)
                ).fetchone()
            if existing is None and clean_ch and clean_handle:
                existing = conn.execute(
                    "SELECT * FROM contacts WHERE lower(channel) = ? AND handle = ?",
                    (clean_ch, clean_handle),
                ).fetchone()

            if existing is not None:
                cid = existing["contact_id"]
                new_tags = json.dumps(tags) if tags is not None else existing["tags_json"]
                vals = {
                    "name": clean_name or existing["name"],
                    "email": clean_email if email is not None else existing["email"],
                    "phone": str(phone).strip() if phone is not None else existing["phone"],
                    "company": str(company).strip() if company is not None else existing["company"],
                    "role": str(role).strip() if role is not None else existing["role"],
                    "channel": clean_ch if channel is not None else existing["channel"],
                    "handle": clean_handle if handle is not None else existing["handle"],
                    "source": str(source).strip() if source is not None else existing["source"],
                    "tags_json": new_tags,
                    "notes": str(notes) if notes is not None else existing["notes"],
                    "updated_at": now,
                }
                conn.execute(
                    """
                    UPDATE contacts SET
                        name = :name, email = :email, phone = :phone, company = :company,
                        role = :role, channel = :channel, handle = :handle, source = :source,
                        tags_json = :tags_json, notes = :notes, updated_at = :updated_at
                    WHERE contact_id = :cid
                    """,
                    {**vals, "cid": cid},
                )
            else:
                cid = contact_id or f"ct_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO contacts (
                        contact_id, name, email, phone, company, role,
                        channel, handle, source, tags_json, notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        clean_name,
                        clean_email,
                        str(phone or "").strip(),
                        str(company or "").strip(),
                        str(role or "").strip(),
                        clean_ch,
                        clean_handle,
                        str(source or "manual").strip(),
                        json.dumps(tags or []),
                        str(notes or ""),
                        now,
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM contacts WHERE contact_id = ?", (cid,)).fetchone()
            contact = self._row_to_contact(row)
            fts_body = " ".join(
                str(contact.get(k) or "")
                for k in ("name", "email", "company", "role", "channel", "handle", "notes")
            )
            self._index_fts(conn, "contact", cid, fts_body)
            return contact

    def get_contact(self, contact_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM contacts WHERE contact_id = ?", (contact_id,)
            ).fetchone()
            return self._row_to_contact(row) if row else None

    def list_contacts(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM contacts ORDER BY updated_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
            return [self._row_to_contact(r) for r in rows]

    def upsert_deal(
        self,
        title: str,
        contact_id: str,
        *,
        deal_id: str | None = None,
        stage: str = "lead",
        value: float = 0.0,
        currency: str = "INR",
        next_follow_up_at: str | None = None,
        owner_note: str | None = None,
    ) -> dict[str, Any]:
        clean_stage = str(stage or "lead").strip().lower()
        if clean_stage not in VALID_DEAL_STAGES:
            raise ValueError(f"Invalid deal stage {stage!r}. Expected one of {VALID_DEAL_STAGES}.")
        now = _utc_now()
        with self._connect() as conn:
            existing = None
            if deal_id:
                existing = conn.execute(
                    "SELECT * FROM deals WHERE deal_id = ?", (deal_id,)
                ).fetchone()
            if existing is not None:
                did = existing["deal_id"]
                conn.execute(
                    """
                    UPDATE deals SET
                        title = ?, stage = ?, value = ?, currency = ?,
                        next_follow_up_at = ?, owner_note = ?, updated_at = ?
                    WHERE deal_id = ?
                    """,
                    (
                        str(title or existing["title"]).strip(),
                        clean_stage,
                        float(value if value is not None else existing["value"]),
                        str(currency or existing["currency"]).strip().upper(),
                        str(next_follow_up_at if next_follow_up_at is not None else existing["next_follow_up_at"]).strip(),
                        str(owner_note if owner_note is not None else existing["owner_note"]),
                        now,
                        did,
                    ),
                )
            else:
                did = deal_id or f"dl_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO deals (
                        deal_id, contact_id, title, stage, value, currency,
                        next_follow_up_at, owner_note, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        did,
                        contact_id,
                        str(title or "Untitled Deal").strip(),
                        clean_stage,
                        float(value or 0.0),
                        str(currency or "INR").strip().upper(),
                        str(next_follow_up_at or "").strip(),
                        str(owner_note or ""),
                        now,
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM deals WHERE deal_id = ?", (did,)).fetchone()
            return dict(row)

    def list_deals(self, stage: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if stage:
                rows = conn.execute(
                    """
                    SELECT d.*, c.name AS contact_name, c.company AS company
                    FROM deals d LEFT JOIN contacts c ON d.contact_id = c.contact_id
                    WHERE d.stage = ? ORDER BY d.updated_at DESC LIMIT ?
                    """,
                    (stage.strip().lower(), max(1, int(limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT d.*, c.name AS contact_name, c.company AS company
                    FROM deals d LEFT JOIN contacts c ON d.contact_id = c.contact_id
                    ORDER BY d.updated_at DESC LIMIT ?
                    """,
                    (max(1, int(limit)),),
                ).fetchall()
            return [dict(r) for r in rows]

    def log_activity(
        self,
        contact_id: str,
        summary: str,
        *,
        kind: str = "note",
        direction: str = "outbound",
        deal_id: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_summary = str(summary or "").strip()
        if not clean_summary:
            raise ValueError("Activity summary is required.")
        with self._connect() as conn:
            return self._insert_activity(conn, contact_id, clean_summary, kind, direction, deal_id, metadata)

    def _insert_activity(self, conn, contact_id, summary, kind, direction, deal_id, metadata):
        aid = f"act_{uuid.uuid4().hex[:10]}"
        conn.execute(
            "INSERT INTO activities (activity_id, contact_id, deal_id, kind, direction, summary, metadata_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (aid, contact_id, str(deal_id or ""), str(kind or "note").strip().lower(),
             str(direction or "outbound").strip().lower(), summary, json.dumps(metadata or {}), _utc_now()),
        )
        self._index_fts(conn, "activity", aid, f"{kind} {direction} {summary}")
        return dict(conn.execute("SELECT * FROM activities WHERE activity_id = ?", (aid,)).fetchone())

    def record_incoming_reply(self, contact_id: str, summary: str, message_key: str) -> bool:
        """Deduplicate mailbox polls, including concurrent syncs and older messages."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute(
                "SELECT 1 FROM activities WHERE contact_id=? AND kind='email_reply' "
                "AND json_extract(metadata_json, '$.message_key')=? LIMIT 1",
                (contact_id, message_key),
            ).fetchone():
                return False
            self._insert_activity(conn, contact_id, summary, "email_reply", "inbound", "", {"message_key": message_key})
            return True

    def list_activities(
        self,
        *,
        contact_id: str | None = None,
        deal_id: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if contact_id:
            clauses.append("contact_id = ?")
            params.append(contact_id)
        if deal_id:
            clauses.append("deal_id = ?")
            params.append(deal_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM activities {where} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def due_followups(self, now_iso: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        cutoff = now_iso or _utc_now()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT d.*, c.name AS contact_name, c.company AS company
                FROM deals d LEFT JOIN contacts c ON d.contact_id = c.contact_id
                WHERE d.stage NOT IN ('won', 'lost')
                  AND d.next_follow_up_at != ''
                  AND d.next_follow_up_at <= ?
                ORDER BY d.next_follow_up_at ASC
                LIMIT ?
                """,
                (cutoff, max(1, int(limit))),
            ).fetchall()
            return [dict(r) for r in rows]

    def pipeline_summary(self, now_iso: str | None = None) -> dict[str, Any]:
        deals = self.list_deals(limit=500)
        stages: dict[str, dict[str, Any]] = {
            s: {"count": 0, "value": 0.0} for s in VALID_DEAL_STAGES
        }
        open_value = 0.0
        for d in deals:
            st = d["stage"]
            if st in stages:
                stages[st]["count"] += 1
                stages[st]["value"] += float(d.get("value") or 0.0)
            if st not in {"won", "lost"}:
                open_value += float(d.get("value") or 0.0)
        due = self.due_followups(now_iso=now_iso)
        return {
            "total_deals": len(deals),
            "open_value": round(open_value, 2),
            "stages": stages,
            "due_followups": due,
        }

    def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        clean = str(query or "").strip()
        if not clean:
            return []
        max_rows = max(1, int(limit))
        with self._connect() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT entity_type, entity_id, body
                    FROM crm_fts WHERE crm_fts MATCH ?
                    ORDER BY bm25(crm_fts) LIMIT ?
                    """,
                    (clean, max_rows),
                ).fetchall()
            except sqlite3.OperationalError:
                rows = conn.execute(
                    """
                    SELECT entity_type, entity_id, body
                    FROM crm_fts WHERE body LIKE ?
                    LIMIT ?
                    """,
                    (f"%{clean}%", max_rows),
                ).fetchall()
            return [dict(r) for r in rows]
