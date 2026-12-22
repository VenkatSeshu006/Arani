"""
Arani Persistent Memory Store
SQLite-backed local persistence.
"""

from contextlib import closing, contextmanager
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from memory.models import (
    MemoryRecord,
    SessionRecord,
    TaskRecord,
    ExecutionEvent,
)


class MemoryStore:
    def __init__(self, db_path: str | Path | None = None):
        self.db_path = (
            Path(db_path)
            if db_path
            else Path(__file__).resolve().parent / "arani_memory.db"
        )

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_database()

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(self.db_path, timeout=10)) as connection, connection:
            connection.row_factory = sqlite3.Row
            yield connection

    def _initialize_database(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
                PRAGMA journal_mode=WAL;

                CREATE TABLE IF NOT EXISTS memories (
                    memory_id TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    category TEXT NOT NULL,
                    project TEXT,
                    importance INTEGER NOT NULL DEFAULT 3,
                    tags TEXT NOT NULL DEFAULT '[]',
                    metadata TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    embedding_json TEXT,
                    embedding_model TEXT
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    task TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    summary TEXT NOT NULL DEFAULT '',
                    metadata TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    session_id TEXT,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    metadata TEXT NOT NULL DEFAULT '{}',
                    FOREIGN KEY(session_id) REFERENCES sessions(session_id)
                );

                CREATE TABLE IF NOT EXISTS execution_events (
                    event_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    arguments TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL,
                    result TEXT NOT NULL DEFAULT '',
                    timestamp TEXT NOT NULL,
                    FOREIGN KEY(session_id) REFERENCES sessions(session_id)
                );

                CREATE INDEX IF NOT EXISTS idx_memories_category
                    ON memories(category);

                CREATE INDEX IF NOT EXISTS idx_memories_project
                    ON memories(project);

                CREATE INDEX IF NOT EXISTS idx_sessions_started
                    ON sessions(started_at);

                CREATE INDEX IF NOT EXISTS idx_tasks_session
                    ON tasks(session_id);

                CREATE INDEX IF NOT EXISTS idx_events_session
                    ON execution_events(session_id);
            """)
            self._init_fts_tables(conn)
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(memories)")}
            if "embedding_json" not in cols:
                conn.execute("ALTER TABLE memories ADD COLUMN embedding_json TEXT")
            if "embedding_model" not in cols:
                conn.execute("ALTER TABLE memories ADD COLUMN embedding_model TEXT")

    def _init_fts_tables(self, conn: sqlite3.Connection) -> None:
        """Create and backfill SQLite FTS5 tables for fast Arani Recall."""
        try:
            conn.executescript("""
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    memory_id UNINDEXED,
                    category,
                    content,
                    tags
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS sessions_fts USING fts5(
                    session_id UNINDEXED,
                    task,
                    summary
                );
            """)
            mem_count = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            fts_mem_count = conn.execute("SELECT COUNT(*) FROM memories_fts").fetchone()[0]
            if mem_count != fts_mem_count:
                conn.execute("DELETE FROM memories_fts")
                conn.execute(
                    "INSERT INTO memories_fts (memory_id, category, content, tags) "
                    "SELECT memory_id, category, content, tags FROM memories"
                )
            sess_count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            fts_sess_count = conn.execute("SELECT COUNT(*) FROM sessions_fts").fetchone()[0]
            if sess_count != fts_sess_count:
                conn.execute("DELETE FROM sessions_fts")
                conn.execute(
                    "INSERT INTO sessions_fts (session_id, task, summary) "
                    "SELECT session_id, task, summary FROM sessions"
                )
        except sqlite3.OperationalError:
            pass

    @staticmethod
    def _fts_query(query: str) -> str:
        tokens = [
            tok for tok in re.findall(r"[A-Za-z0-9_]+", str(query or ""))
            if len(tok) >= 2
        ][:10]
        if not tokens:
            return ""
        return " OR ".join(f'"{tok}"*' for tok in tokens)

    # ---------------------------
    # Memory CRUD
    # ---------------------------

    def save_memory(self, memory: MemoryRecord) -> str:
        with self._connect() as conn:
            tags_json = json.dumps(memory.tags)
            conn.execute("""
                INSERT OR REPLACE INTO memories (
                    memory_id, content, category, project,
                    importance, tags, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                memory.memory_id,
                memory.content,
                memory.category,
                memory.project,
                memory.importance,
                tags_json,
                json.dumps(memory.metadata),
                memory.created_at,
            ))
            try:
                conn.execute("DELETE FROM memories_fts WHERE memory_id = ?", (memory.memory_id,))
                conn.execute(
                    "INSERT INTO memories_fts (memory_id, category, content, tags) VALUES (?, ?, ?, ?)",
                    (memory.memory_id, memory.category, memory.content, tags_json),
                )
            except sqlite3.OperationalError:
                pass

        return memory.memory_id

    def update_memory(self, memory_id: str, updates: dict[str, Any]) -> bool:
        """Update selected memory fields without changing ID or creation time."""
        allowed_fields = {
            "content", "category", "project", "importance", "tags", "metadata"
        }

        if not isinstance(updates, dict):
            raise TypeError("updates must be a dictionary")

        unknown_fields = set(updates) - allowed_fields
        if unknown_fields:
            raise ValueError(f"Unsupported memory fields: {sorted(unknown_fields)}")

        if not updates:
            return self.get_memory(memory_id) is not None

        values = dict(updates)

        if "content" in values:
            if not isinstance(values["content"], str) or not values["content"].strip():
                raise ValueError("content must be a non-empty string")

        if "category" in values:
            if not isinstance(values["category"], str) or not values["category"].strip():
                raise ValueError("category must be a non-empty string")

        if "project" in values:
            if values["project"] is not None and not isinstance(values["project"], str):
                raise TypeError("project must be a string or None")

        if "importance" in values:
            values["importance"] = max(1, min(5, int(values["importance"])))

        if "tags" in values:
            if not isinstance(values["tags"], list):
                raise TypeError("tags must be a list")
            values["tags"] = json.dumps(values["tags"])

        if "metadata" in values:
            if not isinstance(values["metadata"], dict):
                raise TypeError("metadata must be a dictionary")
            values["metadata"] = json.dumps(values["metadata"])

        column_map = {
            "content": "content",
            "category": "category",
            "project": "project",
            "importance": "importance",
            "tags": "tags",
            "metadata": "metadata",
        }

        assignments = ", ".join(
            f"{column_map[key]} = ?" for key in values
        )
        if "content" in values:
            assignments += ", embedding_json = NULL, embedding_model = NULL"
        parameters = list(values.values()) + [memory_id]

        with self._connect() as conn:
            cursor = conn.execute(
                f"UPDATE memories SET {assignments} WHERE memory_id = ?",
                parameters,
            )
            if cursor.rowcount and {"content", "category", "tags"} & values.keys():
                try:
                    conn.execute("DELETE FROM memories_fts WHERE memory_id = ?", (memory_id,))
                    conn.execute(
                        "INSERT INTO memories_fts (memory_id, category, content, tags) "
                        "SELECT memory_id, category, content, tags FROM memories WHERE memory_id = ?",
                        (memory_id,),
                    )
                except sqlite3.OperationalError:
                    pass  # SQLite builds without FTS5.

        return cursor.rowcount > 0

    def get_memory(self, memory_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM memories WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()

        return self._memory_row_to_dict(row) if row else None

    def search_memories(
        self,
        query: str,
        project: str | None = None,
        category: str | None = None,
        limit: int = 10,
    ) -> list[dict]:
        """Retrieve memories using deterministic relevance scoring."""
        stop_words = {
            "the", "and", "for", "with", "that", "this", "from",
            "into", "are", "was", "were", "have", "has", "had",
            "you", "your", "what", "how", "why", "when", "where",
            "can", "could", "would", "should", "about", "all",
            "any", "not", "but", "use", "using", "used",
        }

        query_terms = {
            term.lower()
            for term in re.findall(r"[a-zA-Z0-9_+#.-]+", query)
            if len(term) >= 2 and term.lower() not in stop_words
        }

        if not query_terms:
            return self.list_memories(
                project=project,
                category=category,
                limit=limit,
            )

        conditions = []
        parameters: list[Any] = []

        if project:
            conditions.append("(project = ? OR project IS NULL)")
            parameters.append(project)

        if category:
            conditions.append("category = ?")
            parameters.append(category)

        sql = "SELECT * FROM memories"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY created_at DESC LIMIT 500"

        with self._connect() as conn:
            rows = conn.execute(sql, parameters).fetchall()

        ranked = []

        for row in rows:
            item = self._memory_row_to_dict(row)

            content_tokens = re.findall(
                r"[a-zA-Z0-9_+#.-]+", item["content"].lower()
            )
            content_token_set = set(content_tokens)

            tag_tokens = {
                token.lower()
                for tag in item["tags"]
                for token in re.findall(r"[a-zA-Z0-9_+#.-]+", tag)
            }
            category_tokens = set(
                re.findall(r"[a-zA-Z0-9_+#.-]+", item["category"].lower())
            )

            content_matches = query_terms & content_token_set
            tag_matches = query_terms & tag_tokens
            category_matches = query_terms & category_tokens

            content_frequency = sum(
                content_tokens.count(term) for term in query_terms
            )

            score = (
                content_frequency * 3
                + len(tag_matches) * 4
                + len(category_matches)
                + item["importance"]
            )

            project_match = bool(project and item["project"] == project)
            if project_match:
                score += 2

            if not content_matches and not tag_matches and not category_matches:
                continue

            ranked.append((
                score,
                project_match,
                item["created_at"],
                item,
            ))

        ranked.sort(key=lambda entry: (
            entry[0],
            entry[1],
            entry[2],
        ), reverse=True)

        return [entry[3] for entry in ranked[:max(1, limit)]]
    def explain_memory_search(
        self,
        query: str,
        project: str | None = None,
        category: str | None = None,
        limit: int = 10,
    ) -> list[dict]:
        """Return ranked memory search results with deterministic score explanations."""
        stop_words = {
            "the", "and", "for", "with", "that", "this", "from",
            "into", "are", "was", "were", "have", "has", "had",
            "you", "your", "what", "how", "why", "when", "where",
            "can", "could", "would", "should", "about", "all",
            "any", "not", "but", "use", "using", "used",
        }

        query_terms = {
            term.lower()
            for term in re.findall(r"[a-zA-Z0-9_+#.-]+", query)
            if len(term) >= 2 and term.lower() not in stop_words
        }

        if not query_terms:
            items = self.list_memories(
                project=project,
                category=category,
                limit=limit,
            )
            results = []
            for rank, item in enumerate(items, start=1):
                results.append({
                    **item,
                    "rank": rank,
                    "score": 0,
                    "score_breakdown": {
                        "content": 0,
                        "tags": 0,
                        "category": 0,
                        "importance": 0,
                        "project_boost": 0,
                    },
                    "matched_terms": {
                        "content": [],
                        "tags": [],
                        "category": [],
                    },
                    "reasons": [
                        "Query contained no searchable terms; fallback listing used."
                    ],
                })
            return results

        conditions = []
        parameters: list[Any] = []

        if project:
            conditions.append("(project = ? OR project IS NULL)")
            parameters.append(project)

        if category:
            conditions.append("category = ?")
            parameters.append(category)

        sql = "SELECT * FROM memories"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY created_at DESC LIMIT 500"

        with self._connect() as conn:
            rows = conn.execute(sql, parameters).fetchall()

        ranked = []

        for row in rows:
            item = self._memory_row_to_dict(row)

            content_tokens = re.findall(
                r"[a-zA-Z0-9_+#.-]+", item["content"].lower()
            )
            content_token_set = set(content_tokens)

            tag_tokens = {
                token.lower()
                for tag in item["tags"]
                for token in re.findall(r"[a-zA-Z0-9_+#.-]+", tag)
            }
            category_tokens = set(
                re.findall(r"[a-zA-Z0-9_+#.-]+", item["category"].lower())
            )

            content_matches = query_terms & content_token_set
            tag_matches = query_terms & tag_tokens
            category_matches = query_terms & category_tokens

            content_frequency = sum(
                content_tokens.count(term) for term in query_terms
            )

            content_score = content_frequency * 3
            tag_score = len(tag_matches) * 4
            category_score = len(category_matches)
            importance_score = item["importance"]

            project_match = bool(project and item["project"] == project)
            project_score = 2 if project_match else 0

            score = (
                content_score
                + tag_score
                + category_score
                + importance_score
                + project_score
            )

            if not content_matches and not tag_matches and not category_matches:
                continue

            reasons = []
            if content_matches:
                reasons.append(
                    "Content matched: " + ", ".join(sorted(content_matches))
                )
            if tag_matches:
                reasons.append(
                    "Tag matched: " + ", ".join(sorted(tag_matches))
                )
            if category_matches:
                reasons.append(
                    "Category matched: " + ", ".join(sorted(category_matches))
                )
            reasons.append(f"Importance contributes: {importance_score}")
            if project_match:
                reasons.append("Exact project match: +2")

            ranked.append({
                "sort_score": score,
                "project_match": project_match,
                "created_at": item["created_at"],
                "item": item,
                "score_breakdown": {
                    "content": content_score,
                    "tags": tag_score,
                    "category": category_score,
                    "importance": importance_score,
                    "project_boost": project_score,
                },
                "matched_terms": {
                    "content": sorted(content_matches),
                    "tags": sorted(tag_matches),
                    "category": sorted(category_matches),
                },
                "reasons": reasons,
            })

        ranked.sort(
            key=lambda entry: (
                entry["sort_score"],
                entry["project_match"],
                entry["created_at"],
            ),
            reverse=True,
        )

        results = []
        for rank, entry in enumerate(ranked[:max(1, limit)], start=1):
            results.append({
                **entry["item"],
                "rank": rank,
                "score": entry["sort_score"],
                "score_breakdown": entry["score_breakdown"],
                "matched_terms": entry["matched_terms"],
                "reasons": entry["reasons"],
            })

        return results

    def list_memories(
        self,
        project: str | None = None,
        category: str | None = None,
        limit: int = 50,
    ) -> list[dict]:
        conditions = []
        parameters: list[Any] = []

        if project:
            conditions.append("(project = ? OR project IS NULL)")
            parameters.append(project)

        if category:
            conditions.append("category = ?")
            parameters.append(category)

        sql = "SELECT * FROM memories"

        if conditions:
            sql += " WHERE " + " AND ".join(conditions)

        sql += " ORDER BY importance DESC, created_at DESC LIMIT ?"
        parameters.append(max(1, limit))

        with self._connect() as conn:
            rows = conn.execute(sql, parameters).fetchall()

        return [self._memory_row_to_dict(row) for row in rows]

    def delete_memory(self, memory_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM memories WHERE memory_id = ?",
                (memory_id,),
            )
            try:
                conn.execute("DELETE FROM memories_fts WHERE memory_id = ?", (memory_id,))
            except sqlite3.OperationalError:
                pass

        return cursor.rowcount > 0

    def fts_search(self, query: str, limit: int = 8) -> dict:
        """Fast SQLite FTS5 BM25 recall across memories and past sessions."""
        fts_q = self._fts_query(query)
        bound = max(1, min(int(limit), 25))
        if not fts_q:
            return {"memories": [], "sessions": []}
        mem_hits: list[dict] = []
        sess_hits: list[dict] = []
        with self._connect() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT m.*, bm25(memories_fts) AS rank_score
                    FROM memories_fts
                    JOIN memories m ON m.memory_id = memories_fts.memory_id
                    WHERE memories_fts MATCH ?
                    ORDER BY rank_score ASC, m.importance DESC
                    LIMIT ?
                    """,
                    (fts_q, bound),
                ).fetchall()
                mem_hits = [
                    {**self._memory_row_to_dict(row), "bm25": round(float(row["rank_score"]), 4)}
                    for row in rows
                ]
                s_rows = conn.execute(
                    """
                    SELECT s.*, bm25(sessions_fts) AS rank_score
                    FROM sessions_fts
                    JOIN sessions s ON s.session_id = sessions_fts.session_id
                    WHERE sessions_fts MATCH ?
                    ORDER BY rank_score ASC, s.started_at DESC
                    LIMIT ?
                    """,
                    (fts_q, bound),
                ).fetchall()
                sess_hits = [
                    {**self._session_row_to_dict(row), "bm25": round(float(row["rank_score"]), 4)}
                    for row in s_rows
                ]
            except sqlite3.OperationalError:
                mem_hits = self.search_memories(query, limit=bound)
                sess_hits = []
        return {"memories": mem_hits, "sessions": sess_hits}

    def update_memory_embedding(self, memory_id: str, embedding: list[float], model: str = "") -> None:
        """Persist a computed embedding vector for a memory row."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE memories SET embedding_json = ?, embedding_model = ? WHERE memory_id = ?",
                (json.dumps(embedding), str(model or ""), memory_id),
            )

    @staticmethod
    def _memory_row_to_dict(row) -> dict:
        keys = row.keys()
        return {
            "memory_id": row["memory_id"],
            "content": row["content"],
            "category": row["category"],
            "project": row["project"],
            "importance": row["importance"],
            "tags": json.loads(row["tags"] or "[]"),
            "metadata": json.loads(row["metadata"] or "{}"),
            "created_at": row["created_at"],
            "embedding_json": row["embedding_json"] if "embedding_json" in keys else None,
            "embedding_model": row["embedding_model"] if "embedding_model" in keys else None,
        }

    # ---------------------------
    # Session management
    # ---------------------------

    def create_session(self, session: SessionRecord) -> str:
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO sessions (
                    session_id, task, status, started_at,
                    ended_at, summary, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                session.session_id,
                session.task,
                session.status,
                session.started_at,
                session.ended_at,
                session.summary,
                json.dumps(session.metadata),
            ))
            try:
                conn.execute("DELETE FROM sessions_fts WHERE session_id = ?", (session.session_id,))
                conn.execute(
                    "INSERT INTO sessions_fts (session_id, task, summary) VALUES (?, ?, ?)",
                    (session.session_id, session.task, session.summary),
                )
            except sqlite3.OperationalError:
                pass

        return session.session_id

    def update_session(
        self,
        session_id: str,
        status: str,
        summary: str = "",
        metadata: dict | None = None,
    ) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("""
                UPDATE sessions
                SET status = ?,
                    ended_at = CASE WHEN ? = 'running' THEN NULL ELSE CURRENT_TIMESTAMP END,
                    summary = ?,
                    metadata = COALESCE(?, metadata)
                WHERE session_id = ?
            """, (
                status,
                status,
                summary,
                json.dumps(metadata) if metadata is not None else None,
                session_id,
            ))
            if cursor.rowcount > 0:
                try:
                    row = conn.execute("SELECT task FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
                    task_txt = row["task"] if row else ""
                    conn.execute("DELETE FROM sessions_fts WHERE session_id = ?", (session_id,))
                    conn.execute(
                        "INSERT INTO sessions_fts (session_id, task, summary) VALUES (?, ?, ?)",
                        (session_id, task_txt, summary),
                    )
                except sqlite3.OperationalError:
                    pass

        return cursor.rowcount > 0

    def get_session(self, session_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()

        return self._session_row_to_dict(row) if row else None

    def list_recent_sessions(self, limit: int = 10) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT * FROM sessions
                ORDER BY started_at DESC
                LIMIT ?
            """, (max(1, limit),)).fetchall()

        return [self._session_row_to_dict(row) for row in rows]

    def list_history(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT s.session_id, s.task, s.status, s.started_at, s.ended_at,
                    s.summary,
                    (SELECT COUNT(*) FROM tasks t WHERE t.session_id = s.session_id) AS task_count,
                    (SELECT COUNT(*) FROM execution_events e WHERE e.session_id = s.session_id) AS event_count
                FROM sessions s
                ORDER BY s.started_at DESC
                LIMIT ?
            """, (max(1, min(int(limit), 20)),)).fetchall()
        return [dict(row) for row in rows]

    def delete_session_history(self, session_id: str) -> dict:
        with self._connect() as conn:
            session = conn.execute(
                "SELECT status FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if not session:
                return {"deleted": False, "session_id": session_id, "tasks": 0, "events": 0}
            if session["status"] == "running":
                raise ValueError("A running session's history cannot be deleted.")
            events = conn.execute(
                "DELETE FROM execution_events WHERE session_id = ?", (session_id,)
            ).rowcount
            tasks = conn.execute(
                "DELETE FROM tasks WHERE session_id = ?", (session_id,)
            ).rowcount
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        return {"deleted": True, "session_id": session_id, "tasks": tasks, "events": events}

    def delete_history_before(self, cutoff: str) -> dict:
        with self._connect() as conn:
            sessions = conn.execute(
                "SELECT session_id FROM sessions WHERE started_at < ? AND status != 'running'",
                (cutoff,),
            ).fetchall()
            session_count = len(sessions)
            if not session_count:
                return {"deleted_sessions": 0, "deleted_tasks": 0, "deleted_events": 0}
            events = conn.execute(
                "DELETE FROM execution_events WHERE session_id IN "
                "(SELECT session_id FROM sessions WHERE started_at < ? AND status != 'running')",
                (cutoff,),
            ).rowcount
            tasks = conn.execute(
                "DELETE FROM tasks WHERE session_id IN "
                "(SELECT session_id FROM sessions WHERE started_at < ? AND status != 'running')",
                (cutoff,),
            ).rowcount
            conn.execute(
                "DELETE FROM sessions WHERE started_at < ? AND status != 'running'",
                (cutoff,),
            )
        return {
            "deleted_sessions": session_count,
            "deleted_tasks": tasks,
            "deleted_events": events,
        }

    @staticmethod
    def _session_row_to_dict(row) -> dict:
        return {
            "session_id": row["session_id"],
            "task": row["task"],
            "status": row["status"],
            "started_at": row["started_at"],
            "ended_at": row["ended_at"],
            "summary": row["summary"],
            "metadata": json.loads(row["metadata"] or "{}"),
        }

    # ---------------------------
    # Task tracking
    # ---------------------------

    def save_task(self, task: TaskRecord) -> str:
        with self._connect() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO tasks (
                    task_id, session_id, description, status,
                    result, created_at, completed_at, metadata
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                task.task_id,
                task.session_id,
                task.description,
                task.status,
                task.result,
                task.created_at,
                task.completed_at,
                json.dumps(task.metadata),
            ))

        return task.task_id

    def update_task(
        self,
        task_id: str,
        status: str,
        result: str = "",
        metadata: dict | None = None,
    ) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("""
                UPDATE tasks
                SET status = ?,
                    result = ?,
                    completed_at = CURRENT_TIMESTAMP,
                    metadata = COALESCE(?, metadata)
                WHERE task_id = ?
            """, (
                status,
                result,
                json.dumps(metadata) if metadata is not None else None,
                task_id,
            ))

        return cursor.rowcount > 0

    def list_recent_tasks(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT * FROM tasks
                ORDER BY created_at DESC
                LIMIT ?
            """, (max(1, limit),)).fetchall()

        return [dict(row) for row in rows]

    # ---------------------------
    # Execution event ledger
    # ---------------------------

    def record_event(self, event: ExecutionEvent) -> str:
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO execution_events (
                    event_id, session_id, action, arguments,
                    status, result, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                event.event_id,
                event.session_id,
                event.action,
                json.dumps(event.arguments),
                event.status,
                event.result,
                event.timestamp,
            ))

        return event.event_id

    def get_session_events(self, session_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT * FROM execution_events
                WHERE session_id = ?
                ORDER BY timestamp ASC
            """, (session_id,)).fetchall()

        result = []

        for row in rows:
            item = dict(row)
            item["arguments"] = json.loads(item["arguments"] or "{}")
            result.append(item)

        return result
