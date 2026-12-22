from copy import deepcopy
import pytest

from core.shared_context import SharedContext


def test_initial_context_is_preserved():
    source = {"project": "Arani", "nested": {"value": 1}}
    ctx = SharedContext(source)
    source["nested"]["value"] = 99
    assert ctx.initial_context["nested"]["value"] == 1


def test_snapshot_contains_context_sections():
    ctx = SharedContext({"project": "Arani"})
    snap = ctx.snapshot(2, "inspect", "development")
    assert snap["project"] == "Arani"
    assert snap["step_number"] == 2
    assert snap["action"] == "inspect"
    assert snap["capability"] == "development"
    assert snap["shared_data"] == {}
    assert snap["execution_results"] == []
    assert snap["agent_outputs"] == []


def test_snapshot_is_deeply_isolated():
    ctx = SharedContext({"nested": {"items": [1, 2]}})
    snap = ctx.snapshot()
    snap["nested"]["items"].append(3)
    snap["shared_data"]["new"] = True
    assert ctx.initial_context["nested"]["items"] == [1, 2]
    assert ctx.shared_data == {}


def test_merge_shared_data():
    ctx = SharedContext()
    result = ctx.merge_shared_data({"finding": "important"}, source="ResearchAgent", step_number=1)
    assert result == {"merged": ["finding"], "conflicts": []}
    assert ctx.shared_data == {"finding": "important"}


def test_merge_rejects_overwrite_by_default():
    ctx = SharedContext()
    ctx.merge_shared_data({"key": "original"}, source="AgentA")
    result = ctx.merge_shared_data({"key": "changed"}, source="AgentB")
    assert result["conflicts"] == ["key"]
    assert ctx.shared_data["key"] == "original"


def test_merge_can_explicitly_overwrite():
    ctx = SharedContext()
    ctx.merge_shared_data({"key": 1}, source="AgentA")
    result = ctx.merge_shared_data({"key": 2}, source="AgentB", overwrite=True)
    assert result["merged"] == ["key"]
    assert ctx.shared_data["key"] == 2


def test_merge_rejects_reserved_keys():
    ctx = SharedContext()
    with pytest.raises(ValueError):
        ctx.merge_shared_data({"execution_results": []}, source="BadAgent")


def test_merge_rejects_non_dict():
    ctx = SharedContext()
    with pytest.raises(TypeError):
        ctx.merge_shared_data(["invalid"], source="Agent")  # type: ignore[arg-type]


def test_merge_defensive_copy():
    ctx = SharedContext()
    data = {"payload": [1, 2]}
    ctx.merge_shared_data(data, source="Agent")
    data["payload"].append(3)
    assert ctx.shared_data["payload"] == [1, 2]


def test_record_execution_creates_provenance():
    ctx = SharedContext()
    ctx.record_execution({
        "step_number": 1,
        "agent_name": "ResearchAgent",
        "status": "completed",
        "output": {"finding": "abc"},
        "error": None,
    })
    assert ctx.execution_results[0]["agent_name"] == "ResearchAgent"
    assert ctx.agent_outputs[0]["output"] == {"finding": "abc"}
    assert ctx.history[-1]["event"] == "agent_execution_recorded"


def test_history_tracks_events():
    ctx = SharedContext()
    ctx.merge_shared_data({"a": 1}, source="ResearchAgent")
    ctx.record_execution({"step_number": 1, "agent_name": "ResearchAgent", "status": "completed"})
    assert [event["event"] for event in ctx.history] == [
        "initialized",
        "shared_data_merged",
        "agent_execution_recorded",
    ]


def test_history_is_isolated():
    ctx = SharedContext()
    history = ctx.history
    history.append({"fake": True})
    assert len(ctx.history) == 1


def test_export_is_defensive():
    ctx = SharedContext({"project": "Arani"})
    exported = ctx.export()
    exported["initial_context"]["project"] = "Changed"
    assert ctx.initial_context["project"] == "Arani"
