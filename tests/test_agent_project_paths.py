import pytest


@pytest.mark.parametrize(
    ("file_tool", "fails_first"),
    [("read_file", False), ("inspect_file", False), ("inspect_file", True)],
)
def test_project_relative_file_reads_resolve_inside_active_project(
    tmp_path, monkeypatch, file_tool, fails_first
):
    import core.agent as agent_module

    project = tmp_path / "sample"
    source = project / "calculator" / "calculator.py"
    source.parent.mkdir(parents=True)
    (project / "pyproject.toml").write_text("[project]\nname = 'sample'\n", encoding="utf-8")
    source.write_text("def multiply(a, b):\n    return a * b\n", encoding="utf-8")

    config = {
        "workspace": {"root": str(tmp_path)},
        "memory": {"enabled": False},
        "execution": {"pytest_enabled": True, "python_enabled": True, "timeout_seconds": 30},
        "reliability": {"minimum_successful_actions": 1, "block_on_unresolved_failures": True},
        "security": {"allow_network": False, "web_research_enabled": False},
    }

    class LoopLLM:
        def __init__(self):
            self.calls = 0

        def generate(self, **kwargs):
            self.calls += 1
            expected_reads = 2 if fails_first else 1
            if self.calls <= expected_reads:
                relative_path = (
                    "calculator/missing.py"
                    if fails_first and self.calls == 1
                    else "calculator/calculator.py"
                )
                return (
                    f'{{"action":"{file_tool}","arguments":'
                    f'{{"relative_path":"{relative_path}"}}' + "}"
                )
            assert "def multiply(a, b)" in kwargs["prompt"]
            return '{"action":"finish","answer":"The module defines multiplication."}'

    model = LoopLLM()
    events = []
    monkeypatch.setattr(agent_module, "AraniLLM", lambda: model)
    monkeypatch.setattr(agent_module.AraniAgent, "_load_config", staticmethod(lambda: config))
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)

    result = agent_module.AraniAgent(max_steps=3, event_callback=events.append).run(
        "Read the calculator project module and summarize it."
    )

    assert model.calls == (3 if fails_first else 2)
    assert "Verification: PASSED" in result
    finished_events = [event for event in events if event["type"] == "tool_finished"]
    assert [event["status"] for event in finished_events] == (
        ["failed", "success"] if fails_first else ["success"]
    )
    if fails_first:
        assert finished_events[0]["duration_ms"] >= 0
        assert finished_events[0]["error"].startswith("FileNotFoundError:")


def test_pytest_recovers_a_bad_model_project_path_inside_active_project(tmp_path, monkeypatch):
    import core.agent as agent_module

    project = tmp_path / "sample"
    tests_dir = project / "tests"
    tests_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text("[project]\nname = 'sample'\n", encoding="utf-8")
    (tests_dir / "test_sample.py").write_text(
        "def test_sample():\n    assert 2 + 2 == 4\n", encoding="utf-8"
    )

    config = {
        "workspace": {"root": str(tmp_path)},
        "memory": {"enabled": False},
        "execution": {"pytest_enabled": True, "python_enabled": True, "timeout_seconds": 30},
        "reliability": {"minimum_successful_actions": 1, "block_on_unresolved_failures": True},
        "security": {"allow_network": False, "web_research_enabled": False},
    }

    class LoopLLM:
        def __init__(self):
            self.calls = 0

        def generate(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return (
                    '{"action":"run_pytest","arguments":'
                    '{"relative_path":"sample/misspelled","test_path":"tests"}}'
                )
            assert "PROJECT PATH RECOVERY" in kwargs["prompt"]
            return '{"action":"finish","answer":"The project tests passed."}'

    model = LoopLLM()
    monkeypatch.setattr(agent_module, "AraniLLM", lambda: model)
    monkeypatch.setattr(agent_module.AraniAgent, "_load_config", staticmethod(lambda: config))
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)

    agent = agent_module.AraniAgent(max_steps=2)
    result = agent.run("Run pytest for the sample project.")

    assert model.calls == 2
    assert "Verification: PASSED" in result
    assert "Test result: 1 passed in" in result
    assert agent.last_tool_results[0]["status"] == "success"
    assert "1 passed" in agent.last_tool_results[0]["result"]


def test_failed_pytest_output_is_not_counted_as_success(tmp_path, monkeypatch):
    import core.agent as agent_module

    project = tmp_path / "sample"
    tests_dir = project / "tests"
    tests_dir.mkdir(parents=True)
    (project / "pyproject.toml").write_text("[project]\nname = 'sample'\n", encoding="utf-8")
    (tests_dir / "test_failure.py").write_text(
        "def test_failure():\n    assert False\n", encoding="utf-8"
    )

    config = {
        "workspace": {"root": str(tmp_path)},
        "memory": {"enabled": False},
        "execution": {"pytest_enabled": True, "python_enabled": True, "timeout_seconds": 30},
        "reliability": {"minimum_successful_actions": 1, "block_on_unresolved_failures": True},
        "security": {"allow_network": False, "web_research_enabled": False},
    }

    class LoopLLM:
        def generate(self, **kwargs):
            return '{"action":"run_pytest","arguments":{"relative_path":"sample"}}'

    monkeypatch.setattr(agent_module, "AraniLLM", LoopLLM)
    monkeypatch.setattr(agent_module.AraniAgent, "_load_config", staticmethod(lambda: config))
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)

    agent = agent_module.AraniAgent(max_steps=2)
    result = agent.run("Run pytest for the sample project.")

    assert agent.last_task_status == "incomplete"
    assert agent.last_tool_results[0]["status"] == "failed"
    assert agent.last_tool_results[0]["result"].startswith("PYTEST STATUS: FAILED")
    assert "Verification passed: False" in result


def test_completion_evidence_includes_changed_paths_and_exact_test_summary():
    from core.agent import AraniAgent

    evidence = AraniAgent._completion_evidence([
        {
            "tool": "safe_write_file",
            "status": "success",
            "result": {"path": "sample/greeting.py"},
        },
        {
            "tool": "run_pytest",
            "status": "success",
            "result": "PYTEST STATUS: PASSED\n\nSTDOUT:\n3 passed in 0.02s\n",
        },
    ])

    assert evidence == [
        "Changed paths: sample/greeting.py",
        "Test result: 3 passed in 0.02s",
    ]

