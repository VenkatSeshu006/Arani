from core.agent_registry import AgentRegistry
from core.agent_dispatcher import AgentDispatcher
from core.task_delegator import TaskAssignment


def assignment(agent, capability="development"):
    return TaskAssignment(
        step_number=1,
        description="Perform task",
        action="implementation",
        agent_name=agent,
        capability=capability,
    )


def test_retry_recovers_after_transient_failure():
    registry = AgentRegistry()
    calls = {"count": 0}

    def handler(task, context):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("temporary")
        return "success"

    registry.register("Primary", "Primary", ["development"], handler=handler)

    result = AgentDispatcher(registry, max_retries=1).dispatch([
        assignment("Primary")
    ])

    record = result.records[0]
    assert record.status == "completed"
    assert record.output == "success"
    assert record.recovery["attempts"] == 2
    assert record.recovery["recovered"] is True
    assert calls["count"] == 2


def test_retry_exhaustion_without_fallback():
    registry = AgentRegistry()
    calls = []

    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: calls.append(task) or (_ for _ in ()).throw(RuntimeError("fail"))
    )

    result = AgentDispatcher(
        registry, max_retries=2, enable_fallback=False
    ).dispatch([assignment("Primary")])

    record = result.records[0]
    assert record.status == "failed"
    assert record.recovery["attempts"] == 3
    assert len(calls) == 3


def test_fallback_agent_recovers_primary_failure():
    registry = AgentRegistry()
    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: (_ for _ in ()).throw(RuntimeError("primary down"))
    )
    registry.register(
        "Backup", "Backup", ["development"],
        handler=lambda task, context: "backup success"
    )

    result = AgentDispatcher(registry, max_retries=1).dispatch([
        assignment("Primary")
    ])

    record = result.records[0]
    assert record.status == "completed"
    assert record.agent_name == "Backup"
    assert record.output == "backup success"
    assert record.recovery["recovered"] is True
    assert "Backup" in record.recovery["attempted_agents"]


def test_fallback_only_after_primary_retries():
    registry = AgentRegistry()
    calls = []

    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: calls.append("primary") or (_ for _ in ()).throw(RuntimeError("fail"))
    )
    registry.register(
        "Backup", "Backup", ["development"],
        handler=lambda task, context: calls.append("backup") or "ok"
    )

    result = AgentDispatcher(registry, max_retries=2).dispatch([
        assignment("Primary")
    ])

    assert calls == ["primary", "primary", "primary", "backup"]
    assert result.records[0].status == "completed"


def test_permanent_value_error_does_not_retry_or_fallback():
    registry = AgentRegistry()
    calls = []

    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: calls.append("primary") or (_ for _ in ()).throw(ValueError("bad input"))
    )
    registry.register(
        "Backup", "Backup", ["development"],
        handler=lambda task, context: calls.append("backup") or "ok"
    )

    result = AgentDispatcher(registry, max_retries=3).dispatch([
        assignment("Primary")
    ])

    assert result.records[0].status == "failed"
    assert calls == ["primary"]
    assert result.records[0].recovery["attempts"] == 1


def test_type_error_is_permanent():
    registry = AgentRegistry()
    calls = []

    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: calls.append(1) or (_ for _ in ()).throw(TypeError("invalid type"))
    )

    result = AgentDispatcher(registry, max_retries=3).dispatch([
        assignment("Primary")
    ])

    assert result.records[0].status == "failed"
    assert calls == [1]


def test_no_fallback_candidate_fails_after_retry():
    registry = AgentRegistry()
    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: (_ for _ in ()).throw(RuntimeError("fail"))
    )

    result = AgentDispatcher(registry, max_retries=1).dispatch([
        assignment("Primary")
    ])

    assert result.records[0].status == "failed"
    assert result.records[0].recovery["attempts"] == 2


def test_unavailable_fallback_is_skipped():
    registry = AgentRegistry()
    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: (_ for _ in ()).throw(RuntimeError("fail"))
    )
    registry.register(
        "Backup", "Backup", ["development"],
        status="unavailable",
        handler=lambda task, context: "should not run"
    )

    result = AgentDispatcher(registry).dispatch([assignment("Primary")])

    assert result.records[0].status == "failed"
    assert "Backup" not in result.records[0].recovery["attempted_agents"]


def test_fallback_failure_is_reported():
    registry = AgentRegistry()
    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: (_ for _ in ()).throw(RuntimeError("primary"))
    )
    registry.register(
        "Backup", "Backup", ["development"],
        handler=lambda task, context: (_ for _ in ()).throw(RuntimeError("backup"))
    )

    result = AgentDispatcher(registry, max_retries=0).dispatch([
        assignment("Primary")
    ])

    record = result.records[0]
    assert record.status == "failed"
    assert record.recovery["attempted_agents"] == ["Primary", "Backup"]
    assert "backup" in record.error


def test_retry_limit_validation():
    registry = AgentRegistry()

    for invalid in (-1, 1.5, "2"):
        try:
            AgentDispatcher(registry, max_retries=invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected ValueError for {invalid!r}")


def test_recovery_metadata_in_shared_context():
    registry = AgentRegistry()
    registry.register(
        "Primary", "Primary", ["development"],
        handler=lambda task, context: "done"
    )

    result = AgentDispatcher(registry).dispatch([assignment("Primary")])

    execution = result.context["execution_results"][0]
    assert "recovery" in execution
    assert execution["recovery"]["attempts"] == 1
