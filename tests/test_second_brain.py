from pathlib import Path

from memory.second_brain import (
    check_location,
    create_brain,
    discover_brain_skills,
    get_read_only_dirs,
    resolve_brain,
    rules_of,
    second_brain_block,
)


def test_second_brain_create_resolve_and_rules(tmp_path: Path):
    home = tmp_path / "home"
    home.mkdir()
    root = home / "Notes"
    created = create_brain(
        {
            "root": str(root),
            "raw": str(root / "_raw"),
            "context": str(root / "_context"),
            "research": str(root / "_research"),
            "projects": str(root / "projects"),
            "agents": str(root / ".agents"),
        },
        home=home,
    )
    assert created["ok"] is True
    assert (root / "AGENTS.md").is_file()
    assert (root / "_context" / "index.md").is_file()

    # Running create_brain again must not overwrite AGENTS.md
    (root / "AGENTS.md").write_text("Custom rule", encoding="utf-8")
    again = create_brain({"root": str(root)}, home=home)
    assert again["ok"] is True
    assert (root / "AGENTS.md").read_text(encoding="utf-8") == "Custom rule"

    brain = resolve_brain({"root": str(root)}, home=home)
    assert brain is not None
    assert get_read_only_dirs({"root": str(root)}, home=home) == (brain["raw"],)
    assert rules_of(root)["text"] == "Custom rule"

    block = second_brain_block({"root": str(root)}, home=home, max_chars=1000)
    assert "Second brain:" in block
    assert "Custom rule" in block

    # Reject home root and outside-home paths
    assert check_location(home, home)["ok"] is False
    assert check_location(tmp_path / "outside", home)["ok"] is False

    # Discover read-only vault skills
    skill_dir = root / ".agents" / "skills" / "demo-skill"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: demo\n---\nSteps", encoding="utf-8")
    skills = discover_brain_skills({"root": str(root)}, home=home)
    assert len(skills) == 1
    assert skills[0]["slug"] == "demo-skill"
