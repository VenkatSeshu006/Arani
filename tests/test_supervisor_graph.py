from core.agent_dispatcher import AgentDispatcher
from core.agent_registry import AgentRegistry
from core.planner import PlanStep, TaskPlan
from agents.orchestrator_agent import OrchestratorAgent


class FakePlanner:
    def __init__(self, plan):
        self.plan = plan

    def create_plan(self, task):
        return self.plan


def build_plan(*steps):
    return TaskPlan(
        task_title="Supervisor test",
        goal="Exercise the supervised workflow",
        steps=[
            PlanStep(
                step_number=index,
                description=description,
                action=action,
            )
            for index, (description, action) in enumerate(steps, start=1)
        ],
    )


def evidence(tool, result):
    return [{
        "source": "arani_tool_runtime",
        "tool": tool,
        "status": "success",
        "result": result,
    }]


def test_denied_approval_stops_before_execution(tmp_path):
    called = []
    registry = AgentRegistry()
    registry.register(
        "DeveloperAgent",
        "Implementation test agent",
        ["development"],
        handler=lambda task, context: called.append(task) or {"status": "completed"},
    )
    approval_requests = []
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan(("Delete the obsolete project file", "implementation"))),
        registry=registry,
        risk_approval_callback=lambda kind, details: (
            approval_requests.append((kind, details)) or False
        ),
        checkpoint_path=tmp_path / "supervisor.sqlite3",
    )

    result = orchestrator.run("Delete the obsolete project file")

    assert result["status"] == "approval_denied"
    assert result["execution"] == []
    assert called == []
    assert approval_requests[0][0] == "supervisor_high_impact_action"
    assert approval_requests[0][1]["items"][0]["category"] == "destructive_or_deletion"


def test_source_change_uses_exact_diff_approval_without_duplicate_supervisor_gate(tmp_path, monkeypatch):
    approval_requests = []
    monkeypatch.setattr(
        OrchestratorAgent,
        "_create_execution_registry",
        staticmethod(lambda _options=None: AgentRegistry()),
    )
    orchestrator = OrchestratorAgent(
        arani_agent_options={"arani_upgrade_approval_callback": lambda *_args: True},
        risk_approval_callback=lambda kind, details: (
            approval_requests.append((kind, details)) or True
        ),
        checkpoint_path=tmp_path / "source-approval.sqlite3",
    )

    result = orchestrator._risk_gate_node({
        "task": "Improve Arani by modifying its source code",
        "plan": build_plan(("Update orchestration behavior", "implementation")).model_dump(),
        "thread_id": "source-approval",
        "context": {},
    })

    assert result["approval_granted"] is True
    assert approval_requests == []


def test_custom_registry_keeps_supervisor_gate_for_arani_source_changes(tmp_path):
    approval_requests = []
    orchestrator = OrchestratorAgent(
        registry=AgentRegistry(),
        arani_agent_options={"arani_upgrade_approval_callback": lambda *_args: True},
        risk_approval_callback=lambda kind, details: (
            approval_requests.append((kind, details)) or True
        ),
        checkpoint_path=tmp_path / "custom-source-approval.sqlite3",
    )

    result = orchestrator._risk_gate_node({
        "task": "Improve Arani by modifying its source code",
        "plan": build_plan(("Update orchestration behavior", "implementation")).model_dump(),
        "thread_id": "custom-source-approval",
        "context": {},
    })

    assert result["approval_granted"] is True
    assert approval_requests[0][1]["items"][0]["category"] == "arani_self_modification"


def test_checkpointed_approval_can_resume_and_execute(tmp_path):
    registry = AgentRegistry()
    registry.register(
        "DeveloperAgent",
        "Implementation test agent",
        ["development"],
        handler=lambda task, context: {
            "status": "completed",
            "tool_evidence": evidence(
                "run_pytest",
                "PYTEST STATUS: PASSED\nExit code: 0",
            ),
        },
    )
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan(("Delete the temporary file", "implementation"))),
        registry=registry,
        checkpoint_path=tmp_path / "resume.sqlite3",
    )

    pending = orchestrator.run("Delete the temporary file", thread_id="approval-resume")

    assert pending["status"] == "awaiting_approval"
    assert "execution" not in pending

    completed = orchestrator.resume("approval-resume", approved=True)

    assert completed["status"] == "completed"
    assert completed["verification"]["status"] == "passed"


def test_supervisor_retries_only_the_failed_step(tmp_path):
    calls = {"stable": 0, "flaky": 0}
    registry = AgentRegistry()

    def research_handler(task, context):
        if "stable" in task:
            calls["stable"] += 1
            return {"status": "completed", "tool_evidence": evidence("web_search", "Found facts.")}
        calls["flaky"] += 1
        if calls["flaky"] == 1:
            raise RuntimeError("Temporary research failure")
        return {"status": "completed", "tool_evidence": evidence("web_search", "Found facts.")}

    registry.register(
        "ResearchAgent",
        "Research test agent",
        ["research"],
        handler=research_handler,
    )
    orchestrator = OrchestratorAgent(
        planner=FakePlanner(build_plan(
            ("Research stable background", "research"),
            ("Research flaky detail", "research"),
        )),
        registry=registry,
        dispatcher=AgentDispatcher(registry, max_retries=0, enable_fallback=False),
        max_review_cycles=1,
        checkpoint_path=tmp_path / "repair.sqlite3",
    )

    result = orchestrator.run("Research the topic")

    assert result["status"] == "completed"
    assert result["supervisor"]["review_cycles"] == 1
    assert calls == {"stable": 1, "flaky": 2}
    assert [item["step_number"] for item in result["execution"]] == [1, 2, 2]

