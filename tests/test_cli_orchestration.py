import arani
import pytest


@pytest.fixture(autouse=True)
def legacy_cli(monkeypatch, tmp_path):
    """These tests explicitly exercise the orchestrator and direct tool loop."""
    (tmp_path / "config.yaml").write_text("agent: {runtime: orchestrator}")
    monkeypatch.setattr(arani, "__file__", str(tmp_path / "arani.py"))
    monkeypatch.setenv("ARANI_NO_MEMORY", "1")


def test_cli_routes_non_mcp_tasks_through_orchestrator(monkeypatch):
    entered = iter(["Build a small feature", "exit"])
    calls = []

    class FakeConsole:
        def print(self, *args, **kwargs):
            pass

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeRouter:
        def classify(self, task):
            return {"intent": "TASK"}

    class FakeLLM:
        pass

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            calls.append(("init", kwargs))

        def run(self, task):
            calls.append(("run", task))
            return {"status": "completed"}

    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniRouter", FakeRouter)
    monkeypatch.setattr(arani, "AraniLLM", FakeLLM)
    monkeypatch.setattr(arani, "OrchestratorAgent", FakeOrchestrator)

    arani._run_cli()

    assert calls == [
        ("init", {"arani_agent_options": {
            "arani_upgrade_approval_callback": arani._approve_arani_upgrade,
        }, "risk_approval_callback": arani._approve_supervisor_action, "max_review_cycles": 1}),
        ("run", "Build a small feature"),
    ]


def test_cli_keeps_mcp_tasks_on_direct_approved_tool_loop(monkeypatch):
    entered = iter(["Use an enabled MCP tool", "exit"])
    calls = []
    manager = object()

    class FakeConsole:
        def print(self, *args, **kwargs):
            pass

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeRouter:
        def classify(self, task):
            return {"intent": "TASK"}

    class FakeAgent:
        def __init__(self, **kwargs):
            calls.append(("init", kwargs))

        def run(self, task):
            calls.append(("run", task))
            return "done"

    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniRouter", FakeRouter)
    monkeypatch.setattr(arani, "AraniLLM", lambda: object())
    monkeypatch.setattr(arani, "AraniAgent", FakeAgent)

    arani._run_cli(mcp_manager=manager)

    assert calls == [
        ("init", {
            "mcp_manager": manager,
            "mcp_approval_callback": arani._approve_mcp_tool,
            "arani_upgrade_approval_callback": arani._approve_arani_upgrade,
        }),
        ("run", "Use an enabled MCP tool"),
    ]


def test_cli_keeps_scheduler_requests_on_direct_tool_loop(monkeypatch):
    entered = iter(["Schedule a reminder to review the plan tomorrow", "exit"])
    calls = []

    class FakeConsole:
        def print(self, *args, **kwargs):
            pass

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeRouter:
        def classify(self, task):
            return {"intent": "TASK"}

    class FakeAgent:
        def __init__(self, **kwargs):
            calls.append("direct")

        def run(self, task):
            calls.append(task)
            return "done"

    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniRouter", FakeRouter)
    monkeypatch.setattr(arani, "AraniLLM", lambda: object())
    monkeypatch.setattr(arani, "AraniAgent", FakeAgent)

    arani._run_cli()

    assert calls == ["direct", "Schedule a reminder to review the plan tomorrow"]


def test_cli_routes_explicit_test_requests_through_orchestrator(monkeypatch):
    entered = iter(["Run pytest for this project", "exit"])
    calls = []

    class FakeConsole:
        def print(self, *args, **kwargs):
            pass

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeRouter:
        def classify(self, task):
            return {"intent": "TASK"}

    class FakeOrchestrator:
        def __init__(self, **kwargs):
            calls.append("orchestrated")

        def run(self, task):
            calls.append(task)
            return {"status": "completed"}

    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniRouter", FakeRouter)
    monkeypatch.setattr(arani, "AraniLLM", lambda: object())
    monkeypatch.setattr(arani, "OrchestratorAgent", FakeOrchestrator)

    arani._run_cli()

    assert calls == ["orchestrated", "Run pytest for this project"]


def test_cli_routes_explicit_memory_requests_to_direct_memory_tools(monkeypatch):
    entered = iter(["Remember my preferred language is Python", "exit"])
    calls = []

    class FakeConsole:
        def print(self, *args, **kwargs):
            pass

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeRouter:
        def classify(self, task):
            return {"intent": "TASK"}

    class FakeAgent:
        def __init__(self, **kwargs):
            calls.append("direct")

        def run(self, task):
            calls.append(task)
            return "done"

    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniRouter", FakeRouter)
    monkeypatch.setattr(arani, "AraniLLM", lambda: object())
    monkeypatch.setattr(arani, "AraniAgent", FakeAgent)

    arani._run_cli()

    assert calls == ["direct", "Remember my preferred language is Python"]
