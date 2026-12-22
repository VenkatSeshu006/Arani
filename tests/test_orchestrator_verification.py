from core.planner import TaskPlan, PlanStep
from core.agent_registry import AgentRegistry
from agents.orchestrator_agent import OrchestratorAgent


class FakePlanner:
    def __init__(self, plan):
        self.plan = plan

    def create_plan(self, task):
        return self.plan


def build_plan(action="implementation"):
    return TaskPlan(
        task_title="Verification Test",
        goal="Test verification reporting",
        steps=[
            PlanStep(
                step_number=1,
                description="Execute test task",
                action=action,
            )
        ],
        risks=[],
    )


def build_registry(handler, capabilities=None):
    registry = AgentRegistry()
    registry.register(
        "TestAgent",
        "Verification test agent",
        capabilities or ["development", "implementation"],
        handler=handler,
    )
    return registry


def test_successful_execution_without_validation_needs_review():
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan()),
        registry=build_registry(lambda task, context: {"result": "done"}),
    )

    result = orchestrator.run("Test task")

    assert result["status"] == "needs_review"
    assert result["verification"]["status"] == "needs_review"
    assert result["verification"]["summary"]["needs_review"] == 1
    assert result["verification"]["summary"]["passed"] == 0


def test_agent_verified_flag_does_not_substitute_for_runtime_evidence():
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan()),
        registry=build_registry(
            lambda task, context: {"result": "done", "verified": True}
        ),
    )

    result = orchestrator.run("Test task")

    assert result["status"] == "needs_review"
    assert result["verification"]["status"] == "needs_review"
    assert result["verification"]["summary"]["needs_review"] == 1
    assert result["verification"]["records"][0]["status"] == "needs_review"


def test_failed_execution_is_verification_failed():
    def failing_handler(task, context):
        raise RuntimeError("Execution failed")

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan()),
        registry=build_registry(failing_handler),
    )

    result = orchestrator.run("Test task")

    assert result["status"] == "failed"
    assert result["verification"]["status"] == "failed"
    assert result["verification"]["summary"]["failed"] == 1


def test_verification_report_preserves_execution_status():
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan()),
        registry=build_registry(lambda task, context: {"result": "done"}),
    )

    result = orchestrator.run("Test task")

    assert result["execution"][0]["status"] == "completed"
    assert result["verification"]["records"][0]["status"] == "needs_review"


def test_verification_summary_counts_are_consistent():
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan()),
        registry=build_registry(
            lambda task, context: {"result": "done", "verified": True}
        ),
    )

    result = orchestrator.run("Test task")
    counts = result["verification"]["summary"]

    assert sum(counts.values()) == len(result["verification"]["records"])
    assert set(counts) == {"passed", "failed", "needs_review"}
