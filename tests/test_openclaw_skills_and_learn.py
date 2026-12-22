import arani
from core.router import AraniRouter
from core.workflow_evidence import user_authorized_skill_operations
from skills.loader import SkillLoader


def test_skill_loader_discovers_openclaw_app_skills():
    skills = SkillLoader().discover()
    names = {s.name for s in skills}

    assert len(skills) >= 57
    expected_samples = {
        "github",
        "obsidian",
        "notion",
        "spotify-player",
        "apple-notes",
        "1password",
        "xurl",
    }
    assert expected_samples.issubset(names)


def test_router_routes_skill_creation_and_learning_to_task():
    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for deterministic skill fast-path")

    router = AraniRouter(llm=BoomLLM())
    for prompt in (
        "create a skill called note-taker",
        "learn a skill for summarizing PRs",
    ):
        result = router.classify(prompt)
        assert result["intent"] == "TASK"
        assert result.get("feature") == "skills"


def test_user_authorized_skill_operations_allows_learn():
    ops = user_authorized_skill_operations("learn a new skill from this")
    assert "create" in ops


def test_slash_learn_creates_skill_in_tmp_path(tmp_path, monkeypatch):
    inputs = iter(["pr-summarizer", "## Steps\n1. Inspect diff\n2. Summarize changes"])
    monkeypatch.setattr(arani.console, "input", lambda *args, **kwargs: next(inputs))
    monkeypatch.setattr(arani.Confirm, "ask", lambda *args, **kwargs: True)

    handled = arani._handle_slash_command(
        "/learn",
        model_router=None,
        chat_history=[],
        llm=None,
        arani_root=tmp_path,
    )

    assert handled is True
    skill_file = tmp_path / "skills" / "library" / "pr-summarizer" / "SKILL.md"
    assert skill_file.is_file()
    content = skill_file.read_text(encoding="utf-8")
    assert "pr-summarizer" in content
    assert "Summarize changes" in content
