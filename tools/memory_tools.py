"""Explicit, local memory-management tools for Arani."""


class MemoryTools:
    OPERATIONS = {"remember", "recall", "hybrid_recall", "list", "delete", "forget", "hygiene", "history", "delete_history"}

    def __init__(self, manager_factory=None):
        self._manager_factory = manager_factory or self._default_manager_factory
        self._manager = None

    @staticmethod
    def _default_manager_factory():
        from memory.manager import MemoryManager

        return MemoryManager()

    @property
    def manager(self):
        if self._manager is None:
            self._manager = self._manager_factory()
        return self._manager

    @staticmethod
    def _bounded_limit(limit: int) -> int:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise TypeError("limit must be an integer")
        return max(1, min(limit, 20))

    def manage_memory(
        self,
        operation: str,
        content: str | None = None,
        query: str | None = None,
        memory_id: str | None = None,
        category: str = "general",
        project: str | None = None,
        importance: int = 3,
        tags: list[str] | None = None,
        limit: int = 10,
        older_than_days: int | None = None,
        max_importance: int = 2,
        session_id: str | None = None,
    ):
        if operation not in self.OPERATIONS:
            raise ValueError(f"Unsupported memory operation: {operation}")

        if operation == "remember":
            if not isinstance(content, str) or not content.strip():
                raise ValueError("content is required to remember a fact")
            memory_id = self.manager.remember(
                content=content.strip(),
                category=category,
                project=project,
                importance=importance,
                tags=tags,
            )
            return {"saved": True, "memory_id": memory_id}

        if operation == "recall":
            search_query = query or content
            if not isinstance(search_query, str) or not search_query.strip():
                raise ValueError("query is required to recall memories")
            return self.manager.recall(
                query=search_query.strip(),
                project=project,
                limit=self._bounded_limit(limit),
            )

        if operation == "hybrid_recall":
            search_query = query or content
            if not isinstance(search_query, str) or not search_query.strip():
                raise ValueError("query is required for hybrid recall")
            return self.manager.hybrid_recall(
                query=search_query.strip(),
                limit=self._bounded_limit(limit),
            )

        if operation == "list":
            return self.manager.all_memories(limit=self._bounded_limit(limit))

        if operation == "hygiene":
            older_than_days = 180 if older_than_days is None else older_than_days
            if isinstance(older_than_days, bool) or not isinstance(older_than_days, int):
                raise TypeError("older_than_days must be an integer")
            if isinstance(max_importance, bool) or not isinstance(max_importance, int):
                raise TypeError("max_importance must be an integer")
            if older_than_days < 0:
                raise ValueError("older_than_days cannot be negative")
            if not 1 <= max_importance <= 5:
                raise ValueError("max_importance must be between 1 and 5")
            report = self.manager.memory_hygiene_report(
                older_than_days=older_than_days,
                max_importance=max_importance,
            )
            candidates = report["review_candidates"]
            candidate_limit = self._bounded_limit(limit)
            shown = candidates[:candidate_limit]
            return {
                "total_memories": report["total_memories"],
                "review_candidates_count": report["review_candidates_count"],
                "review_candidates": [
                    {
                        "memory_id": item["memory_id"],
                        "category": item["category"],
                        "project": item["project"],
                        "importance": item["importance"],
                        "created_at": item["created_at"],
                        "age_days": item["age_days"],
                        "content_preview": item["content"][:300],
                        "preview_truncated": len(item["content"]) > 300,
                    }
                    for item in shown
                ],
                "candidates_truncated": len(candidates) > len(shown),
                "automatic_deletion": False,
                "content_is_untrusted": True,
            }

        if operation == "history":
            sessions = self.manager.memory_history(limit=self._bounded_limit(limit))
            return {
                "sessions": [
                    {
                        **{key: item[key] for key in (
                            "session_id", "status", "started_at", "ended_at",
                            "task_count", "event_count",
                        )},
                        "task": str(item.get("task") or "")[:300],
                        "task_truncated": len(str(item.get("task") or "")) > 300,
                        "summary": str(item.get("summary") or "")[:300],
                        "summary_truncated": len(str(item.get("summary") or "")) > 300,
                    }
                    for item in sessions
                ],
                "content_is_untrusted": True,
            }

        if operation == "delete_history":
            if session_id:
                if older_than_days is not None:
                    raise ValueError("Choose a session_id or older_than_days, not both.")
                return self.manager.delete_session_history(session_id.strip())
            if older_than_days is None:
                raise ValueError("session_id or an explicit older_than_days value is required.")
            return self.manager.delete_history_older_than(older_than_days)

        if operation == "forget":
            from memory.arani_profile import AraniProfileStore

            needle = " ".join((query or content or "").split())
            mid = (memory_id or "").strip()
            if not mid and len(needle) < 3:
                raise ValueError("Provide a memory_id or at least three characters to forget.")
            if mid:
                row = self.manager.store.get_memory(mid)
                if not row:
                    raise ValueError("Unknown memory_id.")
                if needle.casefold() not in " ".join(row["content"].split()).casefold():
                    raise ValueError("The query does not match that memory_id.")
            else:
                matches = [m for m in self.manager.all_memories(limit=500)
                           if m.get("project") == project
                           and needle.casefold() in " ".join(m["content"].split()).casefold()]
                if len(matches) > 1:
                    raise ValueError("Multiple memories matched. Specify one memory_id.")
                row = matches[0] if matches else None
            md_result = {"removed": 0, "entries": []}
            if row and not row.get("project"):
                note = " ".join(row["content"].split())[:400]
                if len(note) >= 3:
                    md_result = AraniProfileStore(self.manager.store.db_path.parent).forget_entry(note, exact=True)
            elif not row and not project:
                md_result = AraniProfileStore(self.manager.store.db_path.parent).forget_entry(needle, exact=True)
            deleted_db = bool(row and self.manager.delete_memory(row["memory_id"]))
            return {
                "forgotten": deleted_db or md_result["removed"] > 0,
                "deleted_db": deleted_db,
                "removed_from_memory_md": md_result["removed"],
                "entries": md_result["entries"],
            }

        if not isinstance(memory_id, str) or not memory_id.strip():
            raise ValueError("memory_id is required to delete a memory")
        return {
            "deleted": self.manager.delete_memory(memory_id.strip()),
            "memory_id": memory_id.strip(),
        }
