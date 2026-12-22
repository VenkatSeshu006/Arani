"""
Arani Memory Manager
High-level interface for Arani's persistent memory system.
"""

from datetime import datetime, timedelta, timezone
import json
import re

from memory.models import (
    MemoryRecord,
    SessionRecord,
    TaskRecord,
    ExecutionEvent,
)
from memory.store import MemoryStore


class MemoryManager:
    _SESSION_CONTEXT_STOP_WORDS = {
        "the", "and", "for", "with", "that", "this", "from", "into",
        "are", "was", "were", "have", "has", "had", "you", "your",
        "what", "how", "why", "when", "where", "can", "could", "would",
        "should", "about", "all", "any", "not", "but", "use", "using",
        "used", "please", "exactly", "reply", "respond", "answer", "only",
        "project", "task", "build", "create", "fix", "write", "read",
        "review", "verify", "verified", "success", "successful", "passed",
        "complete", "completed", "implement", "implemented", "work",
    }

    def __init__(self, db_path=None):
        self.store = MemoryStore(db_path=db_path)
        self.active_session: SessionRecord | None = None
        self.active_task: TaskRecord | None = None

    # ---------------------------
    # Session lifecycle
    # ---------------------------

    def start_session(self, task_description: str) -> str:
        session = SessionRecord(task=task_description)
        self.store.create_session(session)

        task = TaskRecord(
            session_id=session.session_id,
            description=task_description,
            status="running",
        )
        self.store.save_task(task)

        self.active_session = session
        self.active_task = task

        return session.session_id

    def end_session(
        self,
        status: str,
        summary: str,
    ) -> None:
        if not self.active_session:
            return

        self.active_session.status = status
        self.active_session.summary = summary

        self.store.update_session(
            session_id=self.active_session.session_id,
            status=status,
            summary=summary,
        )

        if self.active_task:
            self.active_task.status = status
            self.active_task.result = summary

            self.store.update_task(
                task_id=self.active_task.task_id,
                status=status,
                result=summary,
            )

        self.active_session = None
        self.active_task = None

    # ---------------------------
    # Memory creation
    # ---------------------------

    def remember(
        self,
        content: str,
        category: str = "general",
        project: str | None = None,
        importance: int = 3,
        tags: list[str] | None = None,
        metadata: dict | None = None,
        deduplicate: bool = True,
    ) -> str:
        if deduplicate:
            normalized_content = " ".join(content.split()).casefold()

            existing_memories = self.store.list_memories(
                project=project,
                category=category,
                limit=500,
            )

            for existing in existing_memories:
                if existing.get("project") != project:
                    continue

                existing_content = " ".join(
                    existing.get("content", "").split()
                ).casefold()

                if existing_content == normalized_content:
                    return existing["memory_id"]

        memory = MemoryRecord(
            content=content,
            category=category,
            project=project,
            importance=max(1, min(5, importance)),
            tags=tags or [],
            metadata=metadata or {},
        )

        saved_id = self.store.save_memory(memory)
        durability_cats = {
            "fact", "facts", "preference", "preferences", "user_preference",
            "commitment", "commitments", "profile", "personal", "decision",
        }
        tag_set = {str(t).strip().lower() for t in (tags or [])}
        is_safe_tag = not (tag_set & {"untrusted", "system"})
        # Project records stay scoped. The terminal synchronizes replaceable profile fields.
        if (is_safe_tag and not project and not (metadata or {}).get("terminal_slot")
                and str(category or "").strip().lower() in durability_cats):
            try:
                from memory.arani_profile import AraniProfileStore

                profile = AraniProfileStore(self.store.db_path.parent)
                if profile.should_promote(content, category, explicit=bool((metadata or {}).get("explicit_save"))):
                    section = profile.curate_section(content, category)
                    profile.upsert_entry(section, content)
            except Exception:
                pass
        return saved_id

    def update_memory(self, memory_id: str, updates: dict) -> bool:
        """Update selected fields of an existing memory."""
        values = dict(updates)

        if "importance" in values:
            values["importance"] = max(1, min(5, int(values["importance"])))

        return self.store.update_memory(memory_id, values)

    # ---------------------------
    # Memory retrieval
    # ---------------------------

    def recall(
        self,
        query: str,
        project: str | None = None,
        limit: int = 10,
    ) -> list[dict]:
        return self.store.search_memories(
            query=query,
            project=project,
            limit=limit,
        )

    def recent_sessions(self, limit: int = 5) -> list[dict]:
        return self.store.list_recent_sessions(limit=limit)

    def recent_tasks(self, limit: int = 10) -> list[dict]:
        return self.store.list_recent_tasks(limit=limit)

    def memory_history(self, limit: int = 20) -> list[dict]:
        return self.store.list_history(limit=limit)

    def delete_session_history(self, session_id: str) -> dict:
        return self.store.delete_session_history(session_id)

    def delete_history_older_than(self, older_than_days: int) -> dict:
        if isinstance(older_than_days, bool) or not isinstance(older_than_days, int):
            raise TypeError("older_than_days must be an integer")
        if older_than_days < 1:
            raise ValueError("older_than_days must be at least 1")
        cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat()
        return self.store.delete_history_before(cutoff)

    # ---------------------------
    # Execution history
    # ---------------------------

    def record_action(
        self,
        action: str,
        arguments: dict,
        status: str,
        result: str = "",
    ) -> str | None:
        if not self.active_session:
            return None

        event = ExecutionEvent(
            session_id=self.active_session.session_id,
            action=action,
            arguments=arguments,
            status=status,
            result=str(result),
        )

        return self.store.record_event(event)

    # ---------------------------
    # Context builder
    # ---------------------------

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        """Estimate token count deterministically; roughly 4 chars per token."""
        if not text:
            return 0
        return (len(text) + 3) // 4

    def build_context(
        self,
        task_description: str,
        project: str | None = None,
        memory_limit: int = 5,
        session_limit: int = 3,
        context_budget_tokens: int = 1200,
    ) -> str:
        """Build relevance-ranked memory and session context within a budget."""
        fallback = "No relevant prior memory or session history found."

        if context_budget_tokens < 0:
            raise ValueError("context_budget_tokens cannot be negative")
        if memory_limit < 0:
            raise ValueError("memory_limit cannot be negative")
        if session_limit < 0:
            raise ValueError("session_limit cannot be negative")

        if context_budget_tokens == 0:
            return fallback

        memories = self.recall(
            task_description,
            project=project,
            limit=memory_limit,
        )
        task_terms = self._session_context_terms(task_description)
        project_terms = self._session_context_terms(project or "")
        active_session_id = (
            self.active_session.session_id if self.active_session else None
        )
        sessions = [
            session
            for session in self.recent_sessions(limit=session_limit)
            if session.get("session_id") != active_session_id
            and self._session_is_relevant(
                session, task_terms=task_terms, project_terms=project_terms
            )
        ] if session_limit else []

        memory_header = "RELEVANT LONG-TERM MEMORIES:"
        session_header = "RECENT SESSION HISTORY:"

        selected_memories = []

        # Reserve up to 30% of the budget for session history.
        session_reserve = int(context_budget_tokens * 0.30)
        memory_budget = context_budget_tokens - session_reserve

        for item in memories:
            entry = f"- [{item['category']}] {item['content']}"
            candidate = "\\n".join(
                [memory_header, *selected_memories, entry]
            )
            if self._estimate_tokens(candidate) <= memory_budget:
                selected_memories.append(entry)

        memory_section = (
            "\\n".join([memory_header, *selected_memories])
            if selected_memories
            else ""
        )

        session_section_items = []
        for session in sessions:
            summary = session.get("summary") or "(No summary)"
            entry = (
                f"- Task: {session['task']}\\n"
                f"  Status: {session['status']}\\n"
                f"  Summary: {summary}"
            )

            candidate_items = [*session_section_items, entry]
            candidate = "\\n".join([session_header, *candidate_items])
            total_context = "\\n".join(
                part for part in (memory_section, candidate) if part
            )

            if self._estimate_tokens(total_context) <= context_budget_tokens:
                session_section_items.append(entry)

        # If the memory reserve was unused, sessions may still use the
        # remaining total context budget. Oversized entries are skipped.
        sections = []
        if selected_memories:
            sections.extend([memory_header, *selected_memories])

        if session_section_items:
            sections.extend([session_header, *session_section_items])

        context = "\\n".join(sections)

        if not context or self._estimate_tokens(context) > context_budget_tokens:
            return fallback

        return context

    @classmethod
    def _session_context_terms(cls, text: str) -> set[str]:
        return {
            term.lower()
            for term in re.findall(r"[a-zA-Z0-9_+#.-]+", str(text or ""))
            if len(term) >= 3 and term.lower() not in cls._SESSION_CONTEXT_STOP_WORDS
        }

    @classmethod
    def _session_is_relevant(
        cls,
        session: dict,
        *,
        task_terms: set[str],
        project_terms: set[str],
    ) -> bool:
        session_text = " ".join((
            str(session.get("task") or ""),
            str(session.get("summary") or ""),
        ))
        session_terms = cls._session_context_terms(session_text)
        return bool((task_terms | project_terms) & session_terms)

    @staticmethod
    def context_diagnostics(context: str, budget_tokens: int) -> dict:
        """Return deterministic diagnostics for a generated context string."""
        if budget_tokens < 0:
            raise ValueError("budget_tokens cannot be negative")

        memory_count = 0
        session_count = 0
        in_memory_section = False
        in_session_section = False

        for line in (context or "").splitlines():
            if line == "RELEVANT LONG-TERM MEMORIES:":
                in_memory_section = True
                in_session_section = False
                continue

            if line == "RECENT SESSION HISTORY:":
                in_memory_section = False
                in_session_section = True
                continue

            if line.startswith("- "):
                if in_memory_section:
                    memory_count += 1
                elif in_session_section:
                    session_count += 1

        estimated_tokens = MemoryManager._estimate_tokens(context or "")
        utilization = (
            round(estimated_tokens / budget_tokens, 4)
            if budget_tokens > 0
            else 0.0
        )

        return {
            "estimated_tokens": estimated_tokens,
            "budget_tokens": budget_tokens,
            "utilization": utilization,
            "memory_count": memory_count,
            "session_count": session_count,
            "within_budget": estimated_tokens <= budget_tokens,
            "is_empty": not bool(context),
        }

    # ---------------------------
    # Memory inspection
    # ---------------------------

    def all_memories(self, limit: int = 50) -> list[dict]:
        return self.store.list_memories(limit=limit)


    def memory_hygiene_report(
        self,
        older_than_days: int = 180,
        max_importance: int = 2,
    ) -> dict:
        """Report memory ages and non-destructive cleanup review candidates."""
        if older_than_days < 0:
            raise ValueError("older_than_days cannot be negative")
        if not 1 <= max_importance <= 5:
            raise ValueError("max_importance must be between 1 and 5")

        now = datetime.now().astimezone()
        memories = self.store.list_memories(limit=10000)
        aged_memories = []
        review_candidates = []

        for memory in memories:
            created_at = datetime.fromisoformat(
                memory["created_at"].replace("Z", "+00:00")
            )
            if created_at.tzinfo is None:
                created_at = created_at.astimezone()

            age_days = max(0, (now - created_at).days)
            item = {**memory, "age_days": age_days}
            aged_memories.append(item)

            if age_days >= older_than_days and memory.get("importance", 3) <= max_importance:
                review_candidates.append(item)

        return {
            "total_memories": len(aged_memories),
            "review_candidates_count": len(review_candidates),
            "review_candidates": review_candidates,
            "memories": aged_memories,
            "automatic_deletion": False,
        }

    def session_events(self, session_id: str) -> list[dict]:
        return self.store.get_session_events(session_id)

    def delete_memory(self, memory_id: str) -> bool:
        return self.store.delete_memory(memory_id)

    def fts_recall(self, query: str, limit: int = 8) -> dict:
        """Arani Recall: SQLite FTS5 search across memories and prior sessions."""
        return self.store.fts_search(query, limit=limit)

    @staticmethod
    def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
        if not vec_a or not vec_b or len(vec_a) != len(vec_b):
            return 0.0
        dot = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = sum(a * a for a in vec_a) ** 0.5
        norm_b = sum(b * b for b in vec_b) ** 0.5
        if norm_a == 0.0 or norm_b == 0.0:
            return 0.0
        return max(0.0, min(1.0, dot / (norm_a * norm_b)))

    @staticmethod
    def _trigram_similarity(query: str, text: str) -> float:
        q = re.sub(r"\s+", " ", query.lower()).strip()
        t = re.sub(r"\s+", " ", text.lower()).strip()
        if not q or not t:
            return 0.0
        if q in t:
            return 1.0
        q_grams = {q[i : i + 3] for i in range(max(1, len(q) - 2))}
        t_grams = {t[i : i + 3] for i in range(max(1, len(t) - 2))}
        if not q_grams or not t_grams:
            return 0.0
        overlap = len(q_grams & t_grams)
        return overlap / max(len(q_grams), 1)

    def hybrid_recall(
        self,
        query: str,
        limit: int = 8,
        embedding_client=None,
        *, scope: str | None = None,
    ) -> dict:
        """
        Hybrid Arani Recall combining SQLite FTS5 BM25, Codex markdown notes,
        and optional local vector embeddings (with deterministic trigram fallback).
        """
        clean_query = " ".join(str(query or "").split())
        if not clean_query:
            return {"query": "", "mode": "empty", "memories": [], "sessions": [], "codex": []}

        fts = self.store.fts_search(clean_query, limit=max(limit * 2, 12))
        candidates = list(fts.get("memories", []))

        # Expand pool with recent memories so paraphrases still match semantically even if FTS misses
        seen_ids = {m.get("memory_id") for m in candidates if m.get("memory_id")}
        for item in self.store.list_memories(limit=max(limit * 4, 24)):
            if item.get("memory_id") not in seen_ids:
                candidates.append(item)
                seen_ids.add(item.get("memory_id"))

        if scope is not None:
            candidates = [m for m in candidates if (m.get("project") or "").casefold() == scope.casefold()]

        candidates = [m for m in candidates if m.get("category") != "compaction_flush"]
        mode = "fts5+trigram"
        query_vec = None
        doc_vecs: dict[int, list[float]] = {}
        if embedding_client is not None and candidates:
            try:
                model_name = str(getattr(embedding_client, "model_id", "") or getattr(embedding_client, "model", ""))
                uncached_indices: list[int] = []
                uncached_texts: list[str] = []
                for idx, cand in enumerate(candidates[:32]):
                    raw_emb = cand.get("embedding_json")
                    if raw_emb and (cand.get("embedding_model") or "") == model_name:
                        try:
                            vec = json.loads(raw_emb)
                            if isinstance(vec, list) and vec:
                                doc_vecs[idx] = vec
                                continue
                        except Exception:
                            pass
                    uncached_indices.append(idx)
                    uncached_texts.append(str(cand.get("content", ""))[:1000])

                vectors = embedding_client.embed([clean_query] + uncached_texts)
                if len(vectors) == 1 + len(uncached_texts):
                    query_vec = vectors[0]
                    for pos, c_idx in enumerate(uncached_indices):
                        vec = vectors[1 + pos]
                        doc_vecs[c_idx] = vec
                        mid = candidates[c_idx].get("memory_id")
                        if mid and hasattr(self.store, "update_memory_embedding"):
                            try:
                                self.store.update_memory_embedding(mid, vec, model_name)
                            except Exception:
                                pass
                    mode = "fts5+embeddings"
            except Exception:
                query_vec = None
                doc_vecs = {}

        scored: list[dict] = []
        fts_ranks = {
            m.get("memory_id"): 1.0 / (idx + 1)
            for idx, m in enumerate(fts.get("memories", []))
            if m.get("memory_id")
        }
        for idx, item in enumerate(candidates):
            mid = item.get("memory_id")
            content = str(item.get("content", ""))
            bm25_signal = fts_ranks.get(mid, 0.0)
            if query_vec is not None and idx in doc_vecs:
                sem_signal = self._cosine_similarity(query_vec, doc_vecs[idx])
            else:
                sem_signal = self._trigram_similarity(clean_query, content)
            importance_boost = min(1.0, max(1, int(item.get("importance", 3))) / 5.0) * 0.12
            combined = (0.48 * sem_signal) + (0.40 * bm25_signal) + importance_boost
            if combined > 0.14 or mid in fts_ranks:
                scored.append({**item, "recall_score": round(combined, 4), "similarity": sem_signal})

        scored.sort(key=lambda item: item["recall_score"], reverse=True)

        codex_hits = []
        try:
            from memory.arani_profile import AraniProfileStore
            codex_hits = AraniProfileStore(self.store.db_path.parent).search_notes(
                clean_query, limit=limit
            )
        except Exception:
            codex_hits = []

        return {
            "query": clean_query,
            "mode": mode,
            "memories": scored[:limit],
            "sessions": fts.get("sessions", [])[:limit],
            "codex": codex_hits,
        }

    def reflect_and_learn(
        self,
        task: str,
        status: str,
        summary: str,
        project: str | None = None,
    ) -> dict:
        """Do not persist raw task/summary reflections without an explicit learning flow."""
        return {"recorded": False, "reason": "automatic reflection is disabled"}

    def learn_from_conversation(self, user_input: str, assistant_reply: str) -> dict:
        """Keep conversation text out of durable memory unless an explicit API is used."""
        return {"learned": False, "items": [], "reason": "automatic conversation learning is disabled"}

    @staticmethod
    def _parse_created_at(raw: object) -> datetime | None:
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _score_dream_candidate(
        memory: dict,
        now: datetime,
        cat_counts: dict[str, int],
        cat_days: dict[str, set[str]],
        occurrences: int,
    ) -> float:
        """Compute 6-signal weighted dream consolidation score in [0, 1]."""
        text = str(memory.get("content", "")).strip()
        meta = memory.get("metadata") if isinstance(memory.get("metadata"), dict) else {}
        tags = {str(t).strip().lower() for t in (memory.get("tags") or []) if str(t).strip()}
        cat = str(memory.get("category") or "general").strip() or "general"

        importance_sig = min(1.0, max(0.0, float(memory.get("importance", 3) or 3) / 5.0))

        raw_access = meta.get("access_count", meta.get("recall_count", meta.get("hits", 0))) or 0
        try:
            access_count = max(0.0, float(raw_access))
        except (TypeError, ValueError):
            access_count = 0.0
        recall_sig = min(1.0, (access_count + max(0, occurrences - 1)) / 5.0)

        diversity_units = len(tags) + (1 if memory.get("project") else 0)
        diversity_sig = min(1.0, diversity_units / 4.0)

        dt = MemoryManager._parse_created_at(memory.get("created_at"))
        if dt is None:
            recency_sig = 0.5
        else:
            age_days = max(0.0, (now - dt.astimezone(timezone.utc)).total_seconds() / 86400.0)
            recency_sig = max(0.0, min(1.0, 1.0 - (age_days / 30.0)))

        day_span = len(cat_days.get(cat, set()))
        cat_freq = cat_counts.get(cat, 1)
        recurrence_sig = min(1.0, max(day_span, cat_freq) / 4.0)

        richness_sig = min(1.0, len(text) / 200.0)

        score = (
            0.25 * importance_sig
            + 0.20 * recall_sig
            + 0.15 * diversity_sig
            + 0.15 * recency_sig
            + 0.15 * recurrence_sig
            + 0.10 * richness_sig
        )
        return round(max(0.0, min(1.0, score)), 4)

    def consolidate_dreams(self, limit: int = 30, min_score: float = 0.35) -> dict:
        """Consolidate recent memories using 3-phase Light / REM / Deep Dreaming."""
        now = datetime.now(timezone.utc)
        memories = self.all_memories(limit=limit) or []
        from memory.terminal import _PRIVATE
        excluded_tags = {"untrusted", "system", "private", "sensitive", "confidential"}

        # Phase 1: Light Sleep — deduplicate recent memories and exclude untrusted/system
        seen: dict[str, dict] = {}
        occurrences: dict[str, int] = {}
        for m in memories:
            tags = {str(t).strip().lower() for t in (m.get("tags") or []) if str(t).strip()}
            if m.get("category") == "compaction_flush" or tags & excluded_tags or m.get("project") or (m.get("metadata") or {}).get("terminal_slot"):
                continue
            text = str(m.get("content", "")).strip()
            norm = " ".join(text.lower().split())
            # A documented pytest display mode is not a credential assignment.
            import re
            screened = re.sub(r"(?<!\S)--tb=(short|long|auto|line|native|no)(?=\s|$)", r"--tb \1", text)
            if not text or _PRIVATE.search(screened):
                continue
            occurrences[norm] = occurrences.get(norm, 0) + 1
            if norm not in seen:
                seen[norm] = m

        light_items = list(seen.items())

        # Phase 2: REM Sleep — group by category/theme and build reflection lines
        by_category: dict[str, list[dict]] = {}
        cat_days: dict[str, set[str]] = {}
        for _, m in light_items:
            cat = str(m.get("category") or "general").strip() or "general"
            by_category.setdefault(cat, []).append(m)
            dt = self._parse_created_at(m.get("created_at"))
            if dt is not None:
                cat_days.setdefault(cat, set()).add(dt.strftime("%Y-%m-%d"))

        cat_counts = {cat: len(items) for cat, items in by_category.items()}
        rem_lines: list[str] = []
        for cat, items in by_category.items():
            samples = "; ".join(
                " ".join(str(it.get("content", "")).split())[:90]
                for it in items[:2]
            )
            rem_lines.append(f"- **{cat}** ({len(items)}): {samples}")

        # Phase 3: Deep Sleep — 6-signal scoring and promotion to memory/MEMORY.md
        scored: list[tuple[float, dict]] = []
        for norm, m in light_items:
            score = self._score_dream_candidate(
                m,
                now=now,
                cat_counts=cat_counts,
                cat_days=cat_days,
                occurrences=occurrences.get(norm, 1),
            )
            scored.append((score, m))
        scored.sort(key=lambda pair: pair[0], reverse=True)

        promoted_pairs: list[tuple[str, str]] = []
        deep_lines: list[str] = []
        try:
            from memory.arani_profile import AraniProfileStore
            profile = AraniProfileStore(self.store.db_path.parent)
        except Exception:
            profile = None

        for score, m in scored:
            cat = str(m.get("category") or "general").strip() or "general"
            text = " ".join(str(m.get("content", "")).split())
            is_clean_note = len(text) >= 40 and profile is not None and profile.should_promote(text, cat)
            is_promoted = score >= min_score and is_clean_note
            if is_promoted and profile is not None:
                section = profile.curate_section(text, cat)
                promoted_pairs.append((section, text))
            badge = " [promoted]" if is_promoted else ""
            deep_lines.append(f"- ({score:.2f}){badge} [{cat}] {text[:200]}")

        promoted = 0
        if promoted_pairs and profile is not None:
            try:
                for section, note in promoted_pairs:
                    added, _ = profile.upsert_entry(section, note)
                    if added:
                        promoted += 1
            except Exception:
                pass

        light_lines = [
            f"- [{str(m.get('category') or 'general').strip() or 'general'}] "
            f"{' '.join(str(m.get('content', '')).split())[:200]}"
            for _, m in light_items
        ]

        dreams_path = self.store.db_path.parent / "DREAMS.md"
        stamp = now.strftime("%Y-%m-%d %H:%M UTC")
        sections = [
            f"# Arani Dream Consolidation ({stamp})",
            "",
            "## Light Sleep",
            "\n".join(light_lines) if light_lines else "- No eligible memories.",
            "",
            "## REM Sleep",
            "\n".join(rem_lines) if rem_lines else "- No themes to reflect on.",
            "",
            "## Deep Sleep",
            "\n".join(deep_lines) if deep_lines else "- No scored memories.",
            "",
        ]
        dreams_path.write_text("\n".join(sections), encoding="utf-8")
        return {
            "consolidated": len(light_items),
            "path": str(dreams_path),
            "phases": {
                "light": len(light_items),
                "rem": len(rem_lines),
                "deep": len(scored),
            },
            "promoted": promoted,
        }

    def flush_compacted_messages(
        self,
        messages: list[dict],
        source: str = "compaction",
    ) -> dict:
        """Keep bounded operational metadata out of personal memory and prompts."""
        from memory.arani_profile import AraniProfileStore

        count = sum(1 for msg in messages if isinstance(msg, dict) and msg.get("role") == "user")
        if not count:
            return {"flushed": 0, "memory_ids": []}
        AraniProfileStore(self.store.db_path.parent).ensure_defaults()
        mid = self.remember(f"Compacted {count} user/tool messages.", category="compaction_flush",
                            importance=1, tags=[source, "system"])
        return {"flushed": 1, "memory_ids": [mid]}
