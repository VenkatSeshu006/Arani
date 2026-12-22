
import threading

import pytest

from tools.registry import ToolArgumentError, ToolRegistry, ToolNotFoundError


@pytest.fixture
def registry():
    tools = ToolRegistry()
    tools.register(
        name="add",
        description="Add two numbers.",
        function=lambda a, b: a + b,
    )
    return tools


def test_register_and_list_tools(registry):
    tools = registry.list_tools()

    assert len(tools) == 1
    assert tools[0]["name"] == "add"
    assert tools[0]["parameters"] == {
        "type": "object",
        "properties": {"a": {}, "b": {}},
        "required": ["a", "b"],
    }


def test_registry_group_filter_and_typed_schema():
    tools = ToolRegistry()

    def search(query: str, limit: int = 5, cancel_event=None) -> dict:
        return {"query": query, "limit": limit}

    tools.register("search", "Search.", search, group="research")
    tools.register("edit", "Edit.", lambda path: path, group="dev")

    research_tools = tools.list_tools(groups={"research"})
    assert [t["name"] for t in research_tools] == ["search"]
    assert research_tools[0]["parameters"] == {
        "type": "object",
        "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
        "required": ["query"],
    }


def test_execute_registered_tool(registry):
    result = registry.execute(
        "add",
        {"a": 10, "b": 5},
    )

    assert result == 15


def test_unknown_tool_rejected(registry):
    with pytest.raises(ToolNotFoundError):
        registry.execute("delete_everything", {})


def test_duplicate_registration_rejected(registry):
    with pytest.raises(ValueError):
        registry.register(
            "add",
            "Duplicate tool.",
            lambda: None,
        )


def test_arguments_must_be_dictionary(registry):
    with pytest.raises(TypeError):
        registry.execute("add", ["10", "5"])


@pytest.mark.parametrize(
    "arguments",
    [
        {"a": 10},
        {"a": 10, "b": 5, "unexpected": True},
    ],
)
def test_invalid_arguments_are_rejected_before_tool_execution(arguments):
    executed = []
    registry = ToolRegistry()
    registry.register(
        name="record",
        description="Record two required values.",
        function=lambda a, b: executed.append((a, b)),
    )

    with pytest.raises(ToolArgumentError, match="Invalid arguments for tool 'record'"):
        registry.execute("record", arguments)
    assert executed == []


def test_non_callable_tool_rejected_at_registration():
    registry = ToolRegistry()
    with pytest.raises(TypeError, match="must be callable"):
        registry.register("invalid", "Not callable.", None)


def test_task_cancellation_is_injected_only_into_compatible_tools():
    cancel_event = threading.Event()
    cancel_event.set()
    registry = ToolRegistry()
    registry.register(
        name="observe_cancel",
        description="Read the task cancellation signal.",
        function=lambda cancel_event=None: cancel_event.is_set(),
    )
    registry.register(
        name="ordinary",
        description="No cancellation argument.",
        function=lambda: "ok",
    )
    registry.set_cancel_event(cancel_event)

    assert registry.execute("observe_cancel", {}) is True
    assert registry.execute("ordinary", {}) == "ok"
    with pytest.raises(ToolArgumentError, match="managed by Arani"):
        registry.execute("observe_cancel", {"cancel_event": threading.Event()})
