from agents.tester_agent import TestAgent as AraniTestAgent


class FakeAraniAgent:
    def __init__(self, status, tool_results):
        self.last_task_status = status
        self.last_tool_results = tool_results

    def run(self, task, context=None):
        return "Arani test task finished"


def test_test_agent_requires_real_successful_pytest_evidence():
    pytest_output = "PYTEST STATUS: PASSED\\nExit code: 0"
    runner = FakeAraniAgent("completed", [{
        "tool": "run_pytest", "status": "success", "result": pytest_output,
    }])

    result = AraniTestAgent(agent_factory=lambda: runner).run("Run project tests")

    assert result["status"] == "completed"
    assert result["verified"] is True
    assert result["test_evidence"] == pytest_output


def test_test_agent_does_not_claim_pass_without_running_pytest():
    runner = FakeAraniAgent("completed", [{
        "tool": "discover_tests", "status": "success", "result": "Found tests",
    }])

    result = AraniTestAgent(agent_factory=lambda: runner).run("Run project tests")

    assert result["status"] == "needs_review"
    assert result["verified"] is False
    assert result["test_evidence"] is None


def test_test_agent_reports_failed_test_run():
    runner = FakeAraniAgent("failed", [{
        "tool": "run_pytest",
        "status": "success",
        "result": "PYTEST STATUS: FAILED\\nExit code: 1",
    }])

    result = AraniTestAgent(agent_factory=lambda: runner).run("Run project tests")

    assert result["status"] == "failed"
    assert result["verified"] is False


def test_test_agent_executes_pytest_in_the_arani_action_loop(monkeypatch):
    import core.agent as agent_module
    from core.agent import AraniAgent

    class FakeLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"run_pytest","arguments":{"relative_path":".","test_path":"tests"}}',
                '{"action":"finish","answer":"Tests passed."}',
            ])

        def generate(self, **kwargs):
            return next(self.responses)

    class FakeRegistry:
        def list_tools(self):
            return [
                {"name": "run_pytest", "description": "Run bounded pytest"},
            ]

        def execute(self, name, arguments):
            assert name == "run_pytest"
            assert arguments == {"relative_path": ".", "test_path": "tests"}
            return "PYTEST STATUS: PASSED\\nExit code: 0"

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(agent_module.ProjectDiscovery, "resolve", lambda self, task: None)

    runner = AraniAgent(max_steps=2, allowed_tools=AraniTestAgent.ALLOWED_TOOLS)
    runner.registry = FakeRegistry()
    result = AraniTestAgent(agent_factory=lambda: runner).run(
        "Run project tests",
        context={"_authorization_request": "Run pytest for this project"},
    )

    assert result["status"] == "completed"
    assert result["verified"] is True
    assert runner.last_tool_results[0]["tool"] == "run_pytest"


def test_orchestrator_delegates_test_step_through_arani_loop(monkeypatch):
    import core.agent as agent_module
    from agents.orchestrator_agent import OrchestratorAgent
    from core.planner import PlanStep, TaskPlan

    class FakePlanner:
        def create_plan(self, task):
            return TaskPlan(
                task_title="Run project tests",
                goal=task,
                steps=[PlanStep(
                    step_number=1,
                    description="Run the project tests",
                    action="test",
                )],
            )

    class FakeLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"run_pytest","arguments":{"relative_path":".","test_path":"tests"}}',
                '{"action":"finish","answer":"Tests passed."}',
            ])

        def generate(self, **kwargs):
            return next(self.responses)

    class FakeRegistry:
        def list_tools(self):
            return [{"name": "run_pytest", "description": "Run bounded pytest"}]

        def execute(self, name, arguments):
            return "PYTEST STATUS: PASSED\\nExit code: 0"

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "build_registry", lambda **kwargs: FakeRegistry())
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(agent_module.ProjectDiscovery, "resolve", lambda self, task: None)

    orchestrator = OrchestratorAgent(planner=FakePlanner())
    result = orchestrator.run("Run pytest for this project")

    assert result["status"] == "completed"
    assert result["verification"]["status"] == "passed"
    assert result["execution"][0]["agent_name"] == "TestAgent"
    assert result["execution"][0]["output"]["test_evidence"].startswith(
        "PYTEST STATUS: PASSED"
    )
