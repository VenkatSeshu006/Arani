from core.agent_registry import AgentRegistry
from core.agent_dispatcher import AgentDispatcher
from core.task_delegator import TaskAssignment


def make_assignment(step, agent, task, action="implementation", capability="development"):
    return TaskAssignment(
        step_number=step,
        description=task,
        action=action,
        agent_name=agent,
        capability=capability,
    )


def make_registry():
    registry = AgentRegistry()
    return registry


def test_dispatch_executes_handler():
    registry = make_registry()
    registry.register(
        "TestAgent", "Test handler", ["development"],
        handler=lambda task, context: f"executed: {task}",
    )

    result = AgentDispatcher(registry).dispatch([
        make_assignment(1, "TestAgent", "Build feature")
    ])

    assert len(result.records) == 1
    assert result.records[0].status == "completed"
    assert result.records[0].output == "executed: Build feature"
    assert len(result.succeeded) == 1
    assert not result.failed
    assert result.is_successful


def test_context_passed_to_handler():
    registry = make_registry()

    def handler(task, context):
        return context["project_name"]

    registry.register("ContextAgent", "Context test", ["development"], handler=handler)

    result = AgentDispatcher(registry).dispatch(
        [make_assignment(1, "ContextAgent", "Inspect")],
        context={"project_name": "Arani"},
    )

    assert result.records[0].output == "Arani"


def test_step_metadata_added_to_context():
    registry = make_registry()

    def handler(task, context):
        return {
            "step": context["step_number"],
            "action": context["action"],
            "capability": context["capability"],
        }

    registry.register("MetaAgent", "Metadata test", ["development"], handler=handler)

    result = AgentDispatcher(registry).dispatch([
        make_assignment(3, "MetaAgent", "Inspect", "inspect", "development")
    ])

    assert result.records[0].output == {
        "step": 3,
        "action": "inspect",
        "capability": "development",
    }


def test_output_contract_is_passed_to_agent_context():
    registry = make_registry()
    registry.register(
        "ContractAgent",
        "Contract-aware agent",
        ["writing"],
        handler=lambda _task, context: (
            context["expected_outputs"],
            context["acceptance_criteria"],
        ),
    )
    assignment = TaskAssignment(
        step_number=1,
        description="Create a document",
        action="write",
        agent_name="ContractAgent",
        capability="writing",
        expected_outputs=["A saved document."],
        acceptance_criteria=["The document reopens."],
    )

    result = AgentDispatcher(registry).dispatch([assignment])

    assert result.records[0].output == (
        ["A saved document."],
        ["The document reopens."],
    )


def test_previous_results_shared_with_next_handler():
    registry = make_registry()

    def first_handler(task, context):
        return {"finding": "first-step-result"}

    def second_handler(task, context):
        previous = context["execution_results"]
        return previous[0]["output"]["finding"]

    registry.register("FirstAgent", "First", ["development"], handler=first_handler)
    registry.register("SecondAgent", "Second", ["testing"], handler=second_handler)

    assignments = [
        make_assignment(1, "FirstAgent", "Step 1"),
        make_assignment(2, "SecondAgent", "Step 2", "test", "testing"),
    ]

    result = AgentDispatcher(registry).dispatch(assignments)

    assert len(result.records) == 2
    assert result.records[1].output == "first-step-result"
    assert result.is_successful


def test_handler_exception_recorded_and_execution_continues():
    registry = make_registry()

    def failing_handler(task, context):
        raise ValueError("deliberate test failure")

    def succeeding_handler(task, context):
        return "continued"

    registry.register("FailAgent", "Fails", ["development"], handler=failing_handler)
    registry.register("SuccessAgent", "Succeeds", ["testing"], handler=succeeding_handler)

    result = AgentDispatcher(registry).dispatch([
        make_assignment(1, "FailAgent", "Fail"),
        make_assignment(2, "SuccessAgent", "Continue", "test", "testing"),
    ])

    assert result.records[0].status == "failed"
    assert "ValueError: deliberate test failure" == result.records[0].error
    assert result.records[1].status == "completed"
    assert result.records[1].output == "continued"
    assert len(result.failed) == 1
    assert len(result.succeeded) == 1
    assert not result.is_successful


def test_unavailable_agent_is_not_executed():
    registry = make_registry()
    called = []

    registry.register(
        "UnavailableAgent", "Unavailable", ["development"],
        handler=lambda task, context: called.append(task),
        status="unavailable",
    )

    result = AgentDispatcher(registry).dispatch([
        make_assignment(1, "UnavailableAgent", "Should not run")
    ])

    assert result.records[0].status == "failed"
    assert "not available" in result.records[0].error
    assert not called


def test_agent_without_handler_fails_safely():
    registry = make_registry()
    registry.register("EmptyAgent", "No handler", ["development"])

    result = AgentDispatcher(registry).dispatch([
        make_assignment(1, "EmptyAgent", "No execution")
    ])

    assert result.records[0].status == "failed"
    assert "no registered handler" in result.records[0].error


def test_dispatch_empty_assignments():
    registry = make_registry()

    result = AgentDispatcher(registry).dispatch([])

    assert result.records == []
    assert result.succeeded == []
    assert result.failed == []
    assert not result.is_successful


def test_initial_context_is_preserved():
    registry = make_registry()
    registry.register(
        "PreserveAgent", "Preserve context", ["development"],
        handler=lambda task, context: context["existing_value"],
    )

    original_context = {"existing_value": 42}

    result = AgentDispatcher(registry).dispatch(
        [make_assignment(1, "PreserveAgent", "Test")],
        context=original_context,
    )

    assert result.records[0].output == 42
    assert original_context == {"existing_value": 42}


def test_dispatch_rejects_agent_without_required_capability():
    registry = make_registry()
    called = []

    registry.register(
        "RestrictedAgent",
        "Testing-only agent",
        ["testing"],
        handler=lambda task, context: called.append(task) or "executed",
    )

    result = AgentDispatcher(registry).dispatch([
        make_assignment(
            1,
            "RestrictedAgent",
            "Perform development task",
            action="implementation",
            capability="development",
        )
    ])

    assert result.records[0].status == "failed"
    assert "capability" in result.records[0].error.lower()
    assert not called


def test_capability_mismatch_uses_authorized_fallback():
    registry = make_registry()
    calls = []

    registry.register(
        "RestrictedAgent",
        "Testing-only agent",
        ["testing"],
        handler=lambda task, context: calls.append("restricted") or "wrong",
    )

    registry.register(
        "DeveloperAgent",
        "Development agent",
        ["development"],
        handler=lambda task, context: calls.append("developer") or "fallback success",
    )

    result = AgentDispatcher(registry).dispatch([
        make_assignment(
            1,
            "RestrictedAgent",
            "Build feature",
            action="implementation",
            capability="development",
        )
    ])

    assert result.records[0].status == "completed"
    assert result.records[0].output == "fallback success"
    assert calls == ["developer"]
    assert result.records[0].recovery["recovered"] is True