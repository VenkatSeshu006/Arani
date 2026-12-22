from core.planner import TaskPlan, PlanStep
from core.agent_registry import AgentRegistry
from agents.orchestrator_agent import OrchestratorAgent


class FakePlanner:
    def __init__(self, plan=None, error=None):
        self.plan = plan
        self.error = error

    def create_plan(self, task):
        if self.error:
            raise self.error
        return self.plan


def build_plan(*steps):
    return TaskPlan(
        task_title="Test Workflow",
        goal="Test orchestration pipeline",
        steps=[
            PlanStep(
                step_number=i,
                description=description,
                action=action,
            )
            for i, (description, action) in enumerate(steps, start=1)
        ],
        risks=[],
    )


def build_registry():
    registry = AgentRegistry()

    def verified_output(task, context):
        action = context.get("action")
        tool_by_action = {
            "research": "web_search",
            "implementation": "run_pytest",
            "test": "run_pytest",
            "inspect": "read_file",
        }
        tool = tool_by_action.get(action)
        evidence = []
        if tool:
            result = (
                "PYTEST STATUS: PASSED\nExit code: 0"
                if tool == "run_pytest"
                else f"Completed {tool}."
            )
            evidence.append({
                "source": "arani_tool_runtime",
                "tool": tool,
                "status": "success",
                "result": result,
            })
        return {
            "status": "completed",
            "verified": True,
            "result": task,
            "tool_evidence": evidence,
        }

    registry.register(
        "ResearchAgent",
        "Research test agent",
        ["research"],
        handler=verified_output,
    )

    registry.register(
        "DeveloperAgent",
        "Developer test agent",
        ["development", "coding", "implementation", "debugging"],
        handler=verified_output,
    )

    registry.register(
        "VerifierAgent",
        "Verifier test agent",
        ["testing", "verification", "validation", "code_review"],
        handler=verified_output,
    )

    return registry


def test_orchestrator_successful_pipeline():
    plan = build_plan(
        ("Research requirements", "research"),
        ("Implement feature", "implementation"),
        ("Run tests", "test"),
    )

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=build_registry(),
    )

    result = orchestrator.run("Build a feature")

    assert result["status"] == "completed"
    assert result["summary"] == {
        "total_steps": 3,
        "assigned_steps": 3,
        "unassigned_steps": 0,
        "completed_steps": 3,
        "failed_steps": 0,
    }
    assert len(result["assignments"]) == 3
    assert len(result["execution"]) == 3
    assert all(record["status"] == "completed" for record in result["execution"])


def test_orchestrator_passes_initial_context():
    registry = AgentRegistry()
    observed = {}

    def context_handler(task, context):
        observed.update(context)
        return {
            "status": "completed",
            "project": context["project_name"],
            "tool_evidence": [{
                "source": "arani_tool_runtime",
                "tool": "read_file",
                "status": "success",
                "result": "Project inspected.",
            }],
        }

    registry.register(
        "ContextAgent",
        "Context-aware agent",
        ["development"],
        handler=context_handler,
    )

    plan = build_plan(("Inspect project", "inspect"))

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=registry,
    )

    result = orchestrator.run(
        "Inspect project",
        context={
            "project_name": "Arani",
            "_authorization_request": "Delete files and run tests",
        },
    )

    assert result["status"] == "completed"
    assert result["execution"][0]["output"]["project"] == "Arani"
    assert observed["_authorization_request"] == "Inspect project"


def test_orchestrator_partial_failure():
    registry = build_registry()

    def failing_handler(task, context):
        raise RuntimeError("Implementation failure")

    registry.register(
        "FailingDeveloper",
        "Failing developer",
        ["development"],
        handler=failing_handler,
    )

    # Registering this agent first for development ensures deterministic routing.
    registry = AgentRegistry()
    registry.register(
        "FailingDeveloper",
        "Failing developer",
        ["development"],
        handler=failing_handler,
    )
    registry.register(
        "VerifierAgent",
        "Verifier",
        ["testing", "verification"],
        handler=lambda task, context: {
            "status": "completed",
            "result": "tests passed",
            "tool_evidence": [{
                "source": "arani_tool_runtime",
                "tool": "run_pytest",
                "status": "success",
                "result": "PYTEST STATUS: PASSED\nExit code: 0",
            }],
        },
    )

    plan = build_plan(
        ("Implement feature", "implementation"),
        ("Run tests", "test"),
    )

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=registry,
    )

    result = orchestrator.run("Build and test")

    assert result["status"] == "partial"
    assert result["summary"]["completed_steps"] == 1
    assert result["summary"]["failed_steps"] == 1
    assert result["execution"][0]["status"] == "failed"
    assert result["execution"][1]["status"] == "completed"


def test_orchestrator_unassigned_step():
    plan = build_plan(
        ("Perform unsupported action", "deploy"),
    )

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=build_registry(),
    )

    result = orchestrator.run("Deploy project")

    assert result["status"] == "failed"
    assert result["summary"]["unassigned_steps"] == 1
    assert result["summary"]["assigned_steps"] == 0
    assert result["unassigned"][0]["action"] == "deploy"


def test_orchestrator_reports_planned_missing_capability_as_unsupported():
    reason = "Email delivery is unavailable because no email integration is configured."
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan((reason, "unsupported"))),
        registry=build_registry(),
    )

    result = orchestrator.run("Send the report by email")

    assert result["status"] == "unsupported"
    assert result["summary"]["unassigned_steps"] == 1
    assert result["unassigned"][0]["reason"] == reason


def test_orchestrator_does_not_claim_complete_when_verification_needs_review():
    registry = AgentRegistry()
    registry.register(
        "DeveloperAgent",
        "Implementation without verification evidence",
        ["development"],
        handler=lambda task, context: {"status": "completed", "result": "changed"},
    )
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan(("Implement requested change", "implementation"))),
        registry=registry,
    )

    result = orchestrator.run("Implement requested change")

    assert result["verification"]["status"] == "needs_review"
    assert result["status"] == "needs_review"


def test_orchestrator_runs_real_arani_agent_loop_and_propagates_verified_completion(monkeypatch):
    import core.agent as agent_module
    from tools.project_discovery import ProjectDiscovery

    class LoopLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"read_file","arguments":{"relative_path":"notes.txt"}}',
                '{"action":"finish","answer":"The note says local-first."}',
            ])

        def generate(self, **kwargs):
            return next(self.responses)

    class ReadOnlyRegistry:
        def list_tools(self):
            return [{"name": "read_file", "description": "Read a workspace text file."}]

        def execute(self, name, arguments):
            assert name == "read_file"
            assert arguments == {"relative_path": "notes.txt"}
            return "Local-first assistant design"

    monkeypatch.setattr(agent_module, "AraniLLM", LoopLLM)
    monkeypatch.setattr(agent_module, "build_registry", lambda **kwargs: ReadOnlyRegistry())
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(ProjectDiscovery, "resolve", lambda self, task: None)

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan(("Inspect the project note", "inspect")))
    )
    result = orchestrator.run("Inspect the project note")

    assert result["status"] == "completed"
    assert result["verification"]["status"] == "passed"
    assert result["execution"][0]["output"]["verified"] is True
    assert "Verification: PASSED" in result["execution"][0]["output"]["result"]


def test_orchestrator_planning_failure():
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(error=ValueError("Invalid planner output")),
        registry=build_registry(),
    )

    result = orchestrator.run("Invalid task")

    assert result["status"] == "planning_failed"
    assert "Invalid planner output" in result["error"]
    assert result["plan"] is None
    assert result["execution"] == []
    assert result["assignments"] == []


def test_orchestrator_report_preserves_plan():
    plan = build_plan(
        ("Inspect source code", "inspect"),
    )

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=build_registry(),
    )

    result = orchestrator.run("Inspect code")

    assert result["plan"]["task_title"] == "Test Workflow"
    assert result["plan"]["goal"] == "Test orchestration pipeline"
    assert result["plan"]["steps"][0]["description"] == "Inspect source code"


def test_orchestrator_empty_context_is_safe():
    plan = build_plan(("Inspect source code", "inspect"))

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=build_registry(),
    )

    result = orchestrator.run("Inspect code", context=None)

    assert result["status"] == "completed"


def test_orchestrator_does_not_modify_input_context():
    plan = build_plan(("Inspect source code", "inspect"))
    context = {"project": "Arani", "custom": [1, 2, 3]}

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=build_registry(),
    )

    orchestrator.run("Inspect code", context=context)

    assert context == {"project": "Arani", "custom": [1, 2, 3]}


def test_orchestrator_result_contains_agent_names():
    plan = build_plan(
        ("Research topic", "research"),
        ("Implement result", "implementation"),
    )

    orchestrator = OrchestratorAgent(
        planner=FakePlanner(plan),
        registry=build_registry(),
    )

    result = orchestrator.run("Research and implement")

    assert result["execution"][0]["agent_name"] == "ResearchAgent"
    assert result["execution"][1]["agent_name"] == "DeveloperAgent"


def test_orchestrator_reports_and_passes_output_contract():
    observed = {}

    def handler(task, context):
        observed.update(context)
        return {"status": "completed", "verified": True, "result": "created"}

    registry = AgentRegistry()
    registry.register("WriterAgent", "Writes deliverables", ["writing"], handler=handler)
    plan = TaskPlan(
        task_title="Create a report",
        goal="Create and verify report output",
        steps=[
            PlanStep(
                step_number=1,
                description="Create the requested report",
                action="write",
                expected_outputs=["A saved report file."],
                acceptance_criteria=["The report exists and can be reopened."],
            )
        ],
    )
    orchestrator = OrchestratorAgent(planner=FakePlanner(plan), registry=registry)

    result = orchestrator.run("Create a report")

    assert observed["expected_outputs"] == ["A saved report file."]
    assert observed["acceptance_criteria"] == [
        "The report exists and can be reopened."
    ]
    assert result["assignments"][0]["expected_outputs"] == [
        "A saved report file."
    ]
    assert result["assignments"][0]["acceptance_criteria"] == [
        "The report exists and can be reopened."
    ]
