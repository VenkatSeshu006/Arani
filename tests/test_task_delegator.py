from types import SimpleNamespace

import pytest

from agents.bootstrap import create_agent_registry
from core.task_delegator import TaskDelegator


@pytest.fixture
def delegator(monkeypatch):
    monkeypatch.setattr("core.planner.AraniLLM", lambda: object())
    return TaskDelegator(create_agent_registry())


def make_plan(*steps):
    return SimpleNamespace(steps=[
        SimpleNamespace(
            step_number=i,
            description=description,
            action=action,
        )
        for i, (description, action) in enumerate(steps, start=1)
    ])


def test_delegates_research(delegator):
    result = delegator.delegate(make_plan(("Research the API", "research")))
    assert result.assignments[0].agent_name == "ResearchAgent"
    assert result.is_complete


def test_delegates_csv_analysis_to_data_agent(delegator):
    result = delegator.delegate(make_plan(("Summarize the sales CSV", "analyze_data")))

    assert result.assignments[0].agent_name == "DataAgent"
    assert result.assignments[0].capability == "data_analysis"
    assert result.is_complete


def test_delegates_implementation(delegator):
    result = delegator.delegate(make_plan(("Build the feature", "implementation")))
    assert result.assignments[0].agent_name == "DeveloperAgent"


def test_delegates_inspection(delegator):
    result = delegator.delegate(make_plan(("Inspect the code", "inspect")))
    assert result.assignments[0].agent_name == "DeveloperAgent"


def test_delegates_testing(delegator):
    result = delegator.delegate(make_plan(("Run tests", "test")))
    assert result.assignments[0].agent_name == "TestAgent"


def test_delegates_verification(delegator):
    result = delegator.delegate(make_plan(("Verify output", "verify")))
    assert result.assignments[0].agent_name == "VerifierAgent"


def test_delegates_desktop_actions_to_vision_agent(delegator):
    for action in ("desktop", "vision"):
        result = delegator.delegate(make_plan(("Capture the requested screen state", action)))
        assert result.assignments[0].agent_name == "VisionAgent"


def test_web_automation_is_explicitly_unassigned_without_a_capable_agent(delegator):
    result = delegator.delegate(make_plan(("Submit the requested form", "web_automation")))
    assert result.assignments == []
    assert "web_automation" in result.unassigned[0]["reason"]


def test_ambiguous_capability_is_not_assigned_by_registration_order():
    from core.agent_registry import AgentRegistry

    registry = AgentRegistry()
    registry.register("FirstAgent", "First matching agent", ["development"], handler=lambda *_: {})
    registry.register("SecondAgent", "Second matching agent", ["development"], handler=lambda *_: {})

    result = TaskDelegator(registry).delegate(
        make_plan(("Implement a feature", "implementation"))
    )

    assert result.assignments == []
    assert "Multiple agents match" in result.unassigned[0]["reason"]


def test_unknown_action_remains_unassigned(delegator):
    result = delegator.delegate(make_plan(("Do something", "deploy")))
    assert len(result.assignments) == 0
    assert len(result.unassigned) == 1
    assert not result.is_complete


def test_explicitly_unsupported_action_preserves_missing_capability_reason(delegator):
    result = delegator.delegate(make_plan((
        "Sending email is unavailable because no email integration is configured.",
        "unsupported",
    )))

    assert result.assignments == []
    assert result.unassigned[0]["reason"] == (
        "Sending email is unavailable because no email integration is configured."
    )


def test_unavailable_agent_not_selected(delegator):
    delegator.registry.set_status("DeveloperAgent", "unavailable")
    result = delegator.delegate(make_plan(("Build the feature", "implementation")))
    assert len(result.assignments) == 0
    assert len(result.unassigned) == 1


def test_mixed_plan(delegator):
    plan = make_plan(
        ("Research solution", "research"),
        ("Implement solution", "implementation"),
        ("Run tests", "test"),
        ("Unknown action", "deploy"),
    )

    result = delegator.delegate(plan)

    assert len(result.assignments) == 3
    assert len(result.unassigned) == 1
    assert [a.agent_name for a in result.assignments] == [
        "ResearchAgent",
        "DeveloperAgent",
        "TestAgent",
    ]
    assert not result.is_complete


def test_preserves_step_details(delegator):
    result = delegator.delegate(
        make_plan(("Implement authentication", "implementation"))
    )
    assignment = result.assignments[0]

    assert assignment.step_number == 1
    assert assignment.description == "Implement authentication"
    assert assignment.action == "implementation"
    assert assignment.capability == "development"


def test_preserves_output_contract(delegator):
    step = SimpleNamespace(
        step_number=1,
        description="Create a verified workbook",
        action="write",
        expected_outputs=["A saved XLSX workbook."],
        acceptance_criteria=["The workbook reopens and contains the requested sheets."],
    )

    assignment = delegator.delegate(SimpleNamespace(steps=[step])).assignments[0]

    assert assignment.expected_outputs == ["A saved XLSX workbook."]
    assert assignment.acceptance_criteria == [
        "The workbook reopens and contains the requested sheets."
    ]
