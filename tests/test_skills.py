from pathlib import Path

import pytest

from skills.loader import SkillLoader


def create_skill(library, folder, name, description, tags=None, instructions="Test instructions"):
    skill_dir = library / folder
    skill_dir.mkdir(parents=True, exist_ok=True)

    tag_lines = "\n".join(f"  - {tag}" for tag in (tags or []))
    content = (
        "---\n"
        f"name: {name}\n"
        f"description: {description}\n"
        "tags:\n"
        f"{tag_lines}\n"
        "---\n\n"
        f"{instructions}\n"
    )
    (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")
    return skill_dir


def test_discover_skills(tmp_path):
    library = tmp_path / "library"
    create_skill(library, "python", "python", "Python development", ["python"])
    create_skill(library, "devops", "devops", "Infrastructure", ["linux"])

    loader = SkillLoader(library)
    skills = loader.discover()

    assert len(skills) == 2
    assert {skill.name for skill in skills} == {"python", "devops"}


def test_list_skills_returns_metadata(tmp_path):
    library = tmp_path / "library"
    create_skill(library, "python", "python", "Python development", ["python", "testing"])

    loader = SkillLoader(library)
    result = loader.list_skills()

    assert len(result) == 1
    assert result[0]["name"] == "python"
    assert "testing" in result[0]["tags"]
    assert result[0]["path"] is not None


def test_search_skills_by_description_and_tags(tmp_path):
    library = tmp_path / "library"
    create_skill(library, "python", "python", "Python debugging and testing", ["python", "debugging"])
    create_skill(library, "devops", "devops", "Cloud infrastructure automation", ["cloud", "linux"])

    loader = SkillLoader(library)

    results = loader.search("debugging")
    assert results
    assert results[0].name == "python"

    results = loader.search("cloud linux")
    assert results
    assert results[0].name == "devops"


def test_search_returns_empty_for_no_match(tmp_path):
    library = tmp_path / "library"
    create_skill(library, "python", "python", "Python development", ["python"])

    loader = SkillLoader(library)

    assert loader.search("astronomy telescope") == []
    assert loader.search("") == []


def test_load_skill_instructions(tmp_path):
    library = tmp_path / "library"
    create_skill(
        library,
        "python",
        "python",
        "Python development",
        ["python"],
        instructions="Use pytest and type hints.",
    )

    loader = SkillLoader(library)
    skill = loader.load("python")

    assert skill.name == "python"
    assert skill.instructions == "Use pytest and type hints."
    assert skill.path.name == "python"


def test_discovery_skips_malformed_skill(tmp_path):
    library = tmp_path / "library"
    create_skill(library, "valid", "valid", "Valid skill", ["valid"])

    malformed = library / "malformed"
    malformed.mkdir(parents=True)
    (malformed / "SKILL.md").write_text("This has no metadata.", encoding="utf-8")

    loader = SkillLoader(library)
    skills = loader.discover()

    assert len(skills) == 1
    assert skills[0].name == "valid"


def test_load_missing_skill_raises_error(tmp_path):
    loader = SkillLoader(tmp_path / "library")

    with pytest.raises(FileNotFoundError):
        loader.load("nonexistent")


def test_load_rejects_path_traversal(tmp_path):
    loader = SkillLoader(tmp_path / "library")

    with pytest.raises(ValueError):
        loader.load("../outside")

    with pytest.raises(ValueError):
        loader.load("..")


def test_skill_metadata_requires_name_and_description(tmp_path):
    library = tmp_path / "library"
    invalid = library / "invalid"
    invalid.mkdir(parents=True)
    (invalid / "SKILL.md").write_text(
        "---\ntags:\n  - test\n---\nInvalid skill\n",
        encoding="utf-8",
    )

    loader = SkillLoader(library)

    assert loader.discover() == []


def test_load_plugin_skill_from_enabled_roots(tmp_path, monkeypatch):
    plugin_root = tmp_path / "plugin_skills"
    create_skill(
        plugin_root,
        "plugin-helper",
        "plugin-helper",
        "Plugin provided skill",
        ["plugin"],
        instructions="Follow plugin steps.",
    )

    monkeypatch.setattr(
        "integrations.plugins.manager.PluginManager.enabled_skill_roots",
        lambda self: [plugin_root],
    )

    loader = SkillLoader()
    skill = loader.load("plugin-helper")

    assert skill.name == "plugin-helper"
    assert skill.instructions == "Follow plugin steps."
    assert skill.path == (plugin_root / "plugin-helper").resolve()


def test_curator_review_archives_to_archive_dir(tmp_path):
    import os
    import time
    from skills.curator import SkillCurator

    library = tmp_path / "library"
    stale_dir = create_skill(library, "stale-skill", "stale-skill", "Old skill", ["old"])
    stale_md = stale_dir / "SKILL.md"
    old_ts = time.time() - (31 * 86400)
    os.utime(stale_md, (old_ts, old_ts))

    curator = SkillCurator(library)
    curator._review()

    assert not stale_dir.exists()
    archive_skill_root = tmp_path / "archive" / "stale-skill"
    assert archive_skill_root.is_dir()
    assert (archive_skill_root / "SKILL.md").is_file()