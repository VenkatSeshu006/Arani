"""In-memory and SQLite (WAL) backed fact ledger per task."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Iterable

from core.verification.source_check import check_quote_in_source, resolve_case_path
from core.verification.types import Fact


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FactLedger:
    """Persistent quote-verified fact ledger scoped to one task."""

    def __init__(
        self,
        task_id: str,
        case_dir: str | Path,
        *,
        db_path: str | Path | None = None,
        confidential_docs: Iterable[str] = (),
    ) -> None:
        self.task_id = str(task_id or "").strip()
        if not self.task_id:
            raise ValueError("task_id is required.")
        self.case_dir = Path(case_dir).resolve()
        self.db_path = Path(db_path) if db_path is not None else None
        self.confidential_docs = {
            str(d).replace("\\", "/").lstrip("./").lower()
            for d in confidential_docs
            if str(d).strip()
        }
        self._facts: dict[str, Fact] = {}
        if self.db_path is not None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()
            self._load()

    def _connect(self) -> sqlite3.Connection:
        assert self.db_path is not None
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS verified_facts (
                    task_id TEXT NOT NULL,
                    fact_id TEXT NOT NULL,
                    doc TEXT NOT NULL,
                    page INTEGER,
                    quote TEXT NOT NULL,
                    confidential INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (task_id, fact_id)
                )
                """
            )

    def _load(self) -> None:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT fact_id, doc, page, quote, confidential FROM verified_facts "
                "WHERE task_id = ? ORDER BY CAST(SUBSTR(fact_id, 2) AS INTEGER) ASC",
                (self.task_id,),
            ).fetchall()
        self._facts = {
            row["fact_id"]: Fact(
                fact_id=row["fact_id"],
                doc=row["doc"],
                page=row["page"],
                quote=row["quote"],
                confidential=bool(row["confidential"]),
            )
            for row in rows
        }

    def _is_confidential(self, doc: str) -> bool:
        norm = str(doc or "").replace("\\", "/").lstrip("./").lower()
        name = Path(norm).name.lower()
        return norm in self.confidential_docs or name in self.confidential_docs

    def record_fact(self, doc: str, page: int | None, quote: str) -> tuple[Fact | None, str]:
        """Verify quote inside `case_dir/doc` and store it. Returns (Fact, '') or (None, reason)."""
        ok, reason = check_quote_in_source(self.case_dir, doc, page, quote)
        if not ok:
            return None, reason
        rel_doc = str(resolve_case_path(self.case_dir, doc).relative_to(self.case_dir)).replace("\\", "/")
        next_num = len(self._facts) + 1
        while f"F{next_num}" in self._facts:
            next_num += 1
        fact_id = f"F{next_num}"
        fact = Fact(
            fact_id=fact_id,
            doc=rel_doc,
            page=int(page) if page is not None else None,
            quote=str(quote).strip(),
            confidential=self._is_confidential(rel_doc),
        )
        if self.db_path is not None:
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    "INSERT INTO verified_facts (task_id, fact_id, doc, page, quote, confidential, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (self.task_id, fact.fact_id, fact.doc, fact.page, fact.quote, int(fact.confidential), _utc_now()),
                )
        self._facts[fact_id] = fact
        return fact, ""

    def get(self, fact_id: str) -> Fact | None:
        return self._facts.get(str(fact_id or "").strip())

    def all_facts(self) -> list[Fact]:
        return list(self._facts.values())

    def __len__(self) -> int:
        return len(self._facts)
