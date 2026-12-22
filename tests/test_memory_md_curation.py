"""Tests for Muse-style curated MEMORY.md learning, recall, forget, and quiet-time consolidation."""

from __future__ import annotations

from pathlib import Path

from core.heartbeat import ProactiveHeartbeat
from memory.arani_profile import AraniProfileStore
from memory.manager import MemoryManager
from tools.memory_tools import MemoryTools


def test_upsert_forget_and_default_context_snippet(tmp_path: Path):
    store = AraniProfileStore(tmp_path)
    store.write(
        "memory",
        "# Arani — Long-Term Memory\n\n## M004 — ExampleCo NX\n\n- Business website development\n",
    )

    added, text = store.upsert_entry("facts", "Alex is based in Hyderabad, India.")
    assert added is True
    assert "## Facts\n\n- Alex is based in Hyderabad, India." in text
    assert "## M004 — ExampleCo NX" in text

    # Duplicate is ignored
    dup, _ = store.upsert_entry("facts", "Alex is based in Hyderabad, India.")
    assert dup is False

    # Secrets / raw JSON are ignored
    secret_added, _ = store.upsert_entry("facts", "My api_key=sk-1234567890abcdef")
    assert secret_added is False

    pref_added, _ = store.upsert_entry("preferences", "Always ask approval before sending emails.")
    assert pref_added is True
    commit_added, _ = store.upsert_entry("commitments", "Follow up on batch-1 leads by 23 December 2026.")
    assert commit_added is True

    snippet = store.context_snippet(max_chars=2000, query="")
    assert "[Facts]" in snippet
    assert "Hyderabad" in snippet
    assert "[Preferences]" in snippet
    assert "[Commitments]" in snippet

    # Forget removes matching bullets
    forgot = store.forget_entry("batch-1")
    assert forgot["removed"] == 1
    assert "batch-1" not in store.read_all()["memory"].lower()


def test_remember_and_forget_tool_sync_with_memory_md(tmp_path: Path):
    mgr = MemoryManager(db_path=tmp_path / "arani_memory.db")
    tools = MemoryTools(manager_factory=lambda: mgr)

    res = tools.manage_memory(
        "remember",
        content="Prefer concise daily briefings at 8:30 AM IST.",
        category="preference",
        importance=4,
    )
    assert res["saved"] is True
    md = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert "## Preferences" in md
    assert "8:30 AM IST" in md

    forgot = tools.manage_memory("forget", query="8:30 AM IST", memory_id=res["memory_id"])
    assert forgot["forgotten"] is True
    assert forgot["removed_from_memory_md"] == 1
    assert "8:30 AM IST" not in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")


def test_consolidate_dreams_and_heartbeat_promote_curated_sections(tmp_path: Path):
    mem_dir = tmp_path / "memory"
    mem_dir.mkdir(parents=True)
    db_path = mem_dir / "arani_memory.db"
    mgr = MemoryManager(db_path=db_path)
    mgr.remember(
        "Alex focuses ExampleCo NX on websites and AI assistants for education consultancies.",
        category="general",
        importance=3,
    )

    hb = ProactiveHeartbeat(tmp_path)
    first = hb.consolidate_memory_if_due(min_interval_minutes=60)
    assert first is not None
    assert first["consolidated"] >= 1
    # Calling again immediately skips because DREAMS.md is fresh
    assert hb.consolidate_memory_if_due(min_interval_minutes=60) is None
