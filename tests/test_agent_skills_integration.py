from types import SimpleNamespace

from core import agent as agent_module


class FakeLLM:
    pass


class FakeRegistry:
    def list_tools(self):
        return []


class FakeLoader:
    def __init__(self, instructions="Use type hints and test your code."):
        self.instructions = instructions
        self.loaded_names = []

    def load(self, name):
        self.loaded_names.append(name)
        return SimpleNamespace(
            name=name,
            description="Python development guidance",
            instructions=self.instructions,
        )


class FakeSelector:
    def __init__(self, selected=None, instructions="Use type hints and test your code."):
        self.selected = selected or []
        self.loader = FakeLoader(instructions)
        self.select_calls = []

    def select(self, task):
        self.select_calls.append(task)
        return self.selected


def make_agent(monkeypatch, selector=None, memory_enabled=False):
    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "build_registry", lambda: FakeRegistry())
    monkeypatch.setattr(agent_module, "MemoryManager", None)

    config = {
        "agent": {
            "max_steps": 3,
            "max_repair_attempts": 2,
        },
        "reliability": {},
        "memory": {
            "enabled": memory_enabled,
            "context_memory_limit": 5,
            "context_session_limit": 3,
            "auto_record_tasks": True,
            "auto_record_actions": True,
        },
    }

    monkeypatch.setattr(
        agent_module.AraniAgent,
        "_load_config",
        staticmethod(lambda: config),
    )

    if selector is not None:
        monkeypatch.setattr(agent_module, "SkillSelector", lambda: selector)

    return agent_module.AraniAgent()


def test_build_skill_context_selects_and_loads_instructions(monkeypatch):
    skill = SimpleNamespace(name="python-developer")
    selector = FakeSelector(
        selected=[skill],
        instructions="Use type hints and test your code.",
    )
    agent = make_agent(monkeypatch, selector)

    context = agent._build_skill_context("Create a Python application")

    assert "Skill: python-developer" in context
    assert "Python development guidance" in context
    assert "Use type hints and test your code." in context
    assert selector.loader.loaded_names == ["python-developer"]
    assert selector.select_calls == ["Create a Python application"]


def test_run_passes_skill_context_into_agent_loop(monkeypatch):
    skill = SimpleNamespace(name="python-developer")
    selector = FakeSelector(selected=[skill])
    agent = make_agent(monkeypatch, selector)

    captured = {}

    def fake_loop(task, memory_context="", skill_context=""):
        captured["task"] = task
        captured["memory_context"] = memory_context
        captured["skill_context"] = skill_context
        return "Mock task completed.", "completed"

    monkeypatch.setattr(agent, "_run_loop", fake_loop)

    result = agent.run("Create a Python application")

    assert result == "Mock task completed."
    assert captured["task"] == "Create a Python application"
    assert captured["memory_context"] == ""
    assert "Skill: python-developer" in captured["skill_context"]
    assert "Use type hints and test your code." in captured["skill_context"]


def test_no_matching_skill_returns_empty_context(monkeypatch):
    selector = FakeSelector(selected=[])
    agent = make_agent(monkeypatch, selector)

    context = agent._build_skill_context("Do something unrelated")

    assert context == ""
    assert selector.loader.loaded_names == []


def test_skill_selection_failure_falls_back_gracefully(monkeypatch):
    class BrokenSelector:
        loader = FakeLoader()

        def select(self, task):
            raise RuntimeError("Simulated selector failure")

    agent = make_agent(monkeypatch, BrokenSelector())

    context = agent._build_skill_context("Build a Python app")

    assert context == ""


def test_agent_runs_without_skills_engine(monkeypatch):
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    agent = make_agent(monkeypatch)

    captured = {}

    def fake_loop(task, memory_context="", skill_context=""):
        captured["skill_context"] = skill_context
        return "Completed without skills.", "completed"

    monkeypatch.setattr(agent, "_run_loop", fake_loop)

    result = agent.run("Perform a generic task")

    assert result == "Completed without skills."
    assert captured["skill_context"] == ""
    assert agent.skill_selector is None
