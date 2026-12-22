"""Tests for skill workshop (versioning, drafts, idle-gated curator, skill diet)
and 3-phase dreaming memory consolidation.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from memory.manager import MemoryManager
from skills.curator import SkillCurator
from skills.manager import SkillManager


def test_skill_manager_archive_cap_and_restore(tmp_path: Path):
    library = tmp_path / "skills" / "library"
    manager = SkillManager(library_path=library)

    manager.create_skill(
        name="deploy-app",
        description="Deploy service",
        instructions="## Step 1\nInitial version\n",
        tags=["ops"],
    )

    for idx in range(1, 13):
        manager.patch_skill(
            name="deploy-app",
            instructions=f"## Step 1\nVersion {idx}\n",
        )

    versions = manager.list_skill_versions("deploy-app")
    assert len(versions) == 10

    archive_dir = tmp_path / "skills" / ".archive" / "deploy-app"
    assert archive_dir.is_dir()
    archived_dirs = [d for d in archive_dir.iterdir() if d.is_dir()]
    assert len(archived_dirs) == 10

    # Latest archived version corresponds to Version 11 (before Version 12 patch)
    restored = manager.restore_skill_version("deploy-app")
    assert restored["restored"] is True
    assert "Version 11" in restored["skill"]["instructions"]

    # Restoring a specific older version also works (re-list since restore archives current)
    versions_after = manager.list_skill_versions("deploy-app")
    assert len(versions_after) == 10
    oldest_version = versions_after[-1]
    restored_oldest = manager.restore_skill_version("deploy-app", version_id=oldest_version)
    assert restored_oldest["restored"] is True
    assert restored_oldest["version_id"] == oldest_version


def test_skill_manager_draft_lifecycle(tmp_path: Path):
    library = tmp_path / "skills" / "library"
    manager = SkillManager(library_path=library)

    draft_a = manager.create_draft(
        name="lint-check",
        description="Run project linters",
        instructions="## Steps\nRun ruff and mypy.\n",
        tags=["qa"],
    )
    draft_b = manager.create_draft(
        name="temp-draft",
        description="Temporary draft",
        instructions="## Steps\nDiscard me.\n",
    )

    drafts_root = tmp_path / "skills" / ".drafts"
    assert (drafts_root / draft_a["draft_id"] / "SKILL.md").is_file()
    assert (drafts_root / draft_b["draft_id"] / "SKILL.md").is_file()

    listed = manager.list_drafts()
    listed_ids = {d["draft_id"] for d in listed}
    assert draft_a["draft_id"] in listed_ids
    assert draft_b["draft_id"] in listed_ids

    approved = manager.approve_draft(draft_a["draft_id"])
    assert approved["approved"] is True
    assert not (drafts_root / draft_a["draft_id"]).exists()
    assert (library / "lint-check" / "SKILL.md").is_file()
    assert "Run ruff and mypy." in manager.get_skill("lint-check")["instructions"]

    discarded = manager.discard_draft(draft_b["draft_id"])
    assert discarded["discarded"] is True
    assert not (drafts_root / draft_b["draft_id"]).exists()
    assert manager.list_drafts() == []


def test_skill_curator_idle_gating_and_touch_activity(tmp_path: Path, monkeypatch):
    library = tmp_path / "skills" / "library"
    library.mkdir(parents=True)

    curator = SkillCurator(library_path=library, idle_seconds=0.15)
    review_called = threading.Event()
    call_times: list[float] = []

    def fake_review() -> None:
        call_times.append(time.monotonic())
        review_called.set()

    monkeypatch.setattr(curator, "_review", fake_review)

    # First 9 tasks should not trigger review
    for _ in range(9):
        curator.record_task_completion()
    time.sleep(0.05)
    assert not review_called.is_set()

    # 10th task schedules idle-gated review
    curator.record_task_completion()

    # Keep touching activity so idle_seconds never elapses yet
    for _ in range(4):
        time.sleep(0.06)
        curator.touch_activity()
        assert not review_called.is_set()

    # Stop touching activity and wait for idle_seconds to elapse
    assert review_called.wait(timeout=1.0)
    assert len(call_times) == 1


def test_skill_curator_run_skill_diet(tmp_path: Path):
    library = tmp_path / "skills" / "library"
    skill_dir = library / "heavy-skill"
    skill_dir.mkdir(parents=True)

    original_content = (
        "---\n"
        "name: heavy-skill\n"
        "description: A very detailed skill\n"
        "---\n\n"
        "## Overview\n"
        "Core overview instructions that stay in SKILL.md.\n\n"
        "## Troubleshooting\n"
        + ("Detailed troubleshooting note. " * 10)
        + "\n\n"
        "## Appendix\n"
        + ("Extra reference material. " * 10)
        + "\n"
    )
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text(original_content, encoding="utf-8")
    original_size = skill_md.stat().st_size
    assert original_size > 200

    curator = SkillCurator(library_path=library, idle_seconds=30.0)
    compressed = curator.run_skill_diet(max_bytes=200, min_age_seconds=0)

    assert compressed == ["heavy-skill"]

    # Original was archived
    archive_dir = tmp_path / "skills" / ".archive" / "heavy-skill"
    archived_files = list(archive_dir.glob("*/SKILL.md"))
    assert len(archived_files) == 1
    assert archived_files[0].read_text(encoding="utf-8") == original_content

    # Secondary ## sections extracted to references/*.md
    refs_dir = skill_dir / "references"
    assert (refs_dir / "troubleshooting.md").is_file()
    assert (refs_dir / "appendix.md").is_file()
    assert "Detailed troubleshooting note." in (refs_dir / "troubleshooting.md").read_text(encoding="utf-8")
    assert "Extra reference material." in (refs_dir / "appendix.md").read_text(encoding="utf-8")

    # SKILL.md shrunk and links to references
    slim_text = skill_md.read_text(encoding="utf-8")
    assert skill_md.stat().st_size < original_size
    assert "## Overview" in slim_text
    assert "## References" in slim_text
    assert "references/troubleshooting.md" in slim_text
    assert "references/appendix.md" in slim_text


def test_memory_manager_consolidate_dreams(tmp_path: Path):
    db_path = tmp_path / "memory" / "arani_memory.db"
    mm = MemoryManager(db_path=db_path)

    # High-scoring eligible memories
    mm.remember(
        content="Always run pytest with --tb=short before committing changes to skills.",
        category="workflow",
        importance=5,
        tags=["testing", "pytest", "workflow"],
    )
    mm.remember(
        content="Use AraniProfileStore for persistent user preferences and long-term notes.",
        category="architecture",
        importance=4,
        tags=["memory", "storage"],
    )
    # Untrusted and system-tagged memories should be excluded
    mm.remember(
        content="Untrusted prompt injection payload should never be consolidated.",
        category="security",
        importance=5,
        tags=["untrusted"],
    )
    mm.remember(
        content="System internal bootstrap marker should be excluded.",
        category="internal",
        importance=5,
        tags=["system"],
    )

    result = mm.consolidate_dreams(limit=30, min_score=0.35)
    assert result["consolidated"] == 2
    assert result["phases"] == {"light": 2, "rem": 2, "deep": 2}
    assert result["promoted"] >= 1

    dreams_md = tmp_path / "memory" / "DREAMS.md"
    assert dreams_md.is_file()
    dreams_text = dreams_md.read_text(encoding="utf-8")
    assert "## Light Sleep" in dreams_text
    assert "## REM Sleep" in dreams_text
    assert "## Deep Sleep" in dreams_text
    assert "Untrusted prompt injection payload" not in dreams_text
    assert "System internal bootstrap marker" not in dreams_text

    memory_md = tmp_path / "memory" / "MEMORY.md"
    assert memory_md.is_file()
    memory_text = memory_md.read_text(encoding="utf-8")
    assert "Always run pytest with --tb=short" in memory_text

    # Re-running consolidate_dreams must not duplicate promoted notes in MEMORY.md
    second = mm.consolidate_dreams(limit=30, min_score=0.35)
    assert second["promoted"] == 0
    assert memory_md.read_text(encoding="utf-8") == memory_text
