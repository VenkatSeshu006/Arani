from agents.developer_agent import DeveloperAgent
from agents.research_agent import ResearchAgent


class FakeAraniAgent:
    def __init__(self, status, result):
        self.last_task_status = status
        self.result = result
        self.tasks = []

    def run(self, task, context=None):
        self.tasks.append((task, context))
        return self.result


def test_developer_agent_runs_arani_loop_and_reports_status():
    runner = FakeAraniAgent("completed", "change implemented and verified")
    agent = DeveloperAgent(agent_factory=lambda: runner)

    result = agent.run("Fix the calculator")

    assert runner.tasks == [("Fix the calculator", None)]
    assert result["status"] == "completed"
    assert result["result"] == "change implemented and verified"


def test_research_agent_runs_arani_loop_and_reports_failure():
    runner = FakeAraniAgent("failed", "local research tools are unavailable")
    agent = ResearchAgent(agent_factory=lambda: runner)

    result = agent.run("Research the project API")

    assert runner.tasks == [("Research the project API", None)]
    assert result["status"] == "failed"
    assert result["result"] == "local research tools are unavailable"


def test_specialist_agent_does_not_claim_success_without_loop_status():
    runner = FakeAraniAgent(None, "result needs confirmation")
    result = DeveloperAgent(agent_factory=lambda: runner).run("Implement feature")

    assert result["status"] == "needs_review"


def test_specialist_agent_passes_delegated_context_to_arani_loop():
    runner = FakeAraniAgent("completed", "used prior findings")
    context = {"prior_results": [{"output": "Relevant API detail"}]}
    result = ResearchAgent(agent_factory=lambda: runner).run("Continue research", context)

    assert runner.tasks == [("Continue research", context)]
    assert result["result"] == "used prior findings"


def test_specialist_agents_default_to_task_scoped_tool_sets(monkeypatch):
    import core.agent as agent_module

    created = []

    class ScopedRunner(FakeAraniAgent):
        def __init__(self, allowed_tools):
            super().__init__("completed", "done")
            created.append(allowed_tools)

    monkeypatch.setattr(agent_module, "AraniAgent", ScopedRunner)
    DeveloperAgent().run("Implement a feature")
    ResearchAgent().run("Research a feature")

    assert created[0] == DeveloperAgent.ALLOWED_TOOLS
    assert "safe_write_file" in created[0]
    assert "safe_write_file" not in created[1]
    assert "web_search" in created[1]
