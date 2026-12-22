import pytest

from core.agent_registry import AgentRegistry, AgentNotFoundError


@pytest.fixture
def registry():
    agents = AgentRegistry()
    agents.register(
        name="ResearchAgent",
        description="Research and gather information.",
        capabilities=["research", "web_search"],
    )
    agents.register(
        name="DeveloperAgent",
        description="Implement and modify code.",
        capabilities=["coding", "debugging"],
    )
    return agents


def test_register_and_list_agents(registry):
    agents = registry.list_agents()
    assert len(agents) == 2
    assert agents[0].name == "ResearchAgent"


def test_get_agent_by_name_case_insensitive(registry):
    agent = registry.get("researchagent")
    assert agent.name == "ResearchAgent"


def test_find_agents_by_capability(registry):
    matches = registry.get_by_capability("RESEARCH")
    assert len(matches) == 1
    assert matches[0].name == "ResearchAgent"


def test_unknown_agent_rejected(registry):
    with pytest.raises(AgentNotFoundError):
        registry.get("UnknownAgent")


def test_duplicate_registration_rejected(registry):
    with pytest.raises(ValueError):
        registry.register("ResearchAgent", "Duplicate", ["research"])


def test_invalid_capability_rejected():
    registry = AgentRegistry()
    with pytest.raises(ValueError):
        registry.register("Test", "Test agent", [""])


def test_agent_requires_capability():
    registry = AgentRegistry()
    with pytest.raises(ValueError):
        registry.register("Test", "Test agent", [])


def test_status_change(registry):
    registry.set_status("ResearchAgent", "disabled")
    assert registry.get("ResearchAgent").status == "disabled"


def test_unavailable_agents_excluded_from_capability_lookup(registry):
    registry.set_status("ResearchAgent", "unavailable")
    assert registry.get_by_capability("research") == []
    assert len(registry.get_by_capability("research", include_unavailable=True)) == 1


def test_list_can_filter_unavailable(registry):
    registry.set_status("ResearchAgent", "disabled")
    assert len(registry.list_agents()) == 2
    assert len(registry.list_agents(include_unavailable=False)) == 1


def test_invalid_status_rejected(registry):
    with pytest.raises(ValueError):
        registry.set_status("ResearchAgent", "broken")


def test_unregister_agent(registry):
    removed = registry.unregister("ResearchAgent")
    assert removed.name == "ResearchAgent"
    assert len(registry.list_agents()) == 1


def test_unregister_unknown_agent_rejected(registry):
    with pytest.raises(AgentNotFoundError):
        registry.unregister("GhostAgent")


def test_handler_must_be_callable():
    registry = AgentRegistry()
    with pytest.raises(TypeError):
        registry.register(
            "BadAgent", "Bad handler", ["testing"], handler="not_callable"
        )


def test_agent_can_register_without_handler():
    registry = AgentRegistry()
    agent = registry.register("FutureAgent", "Future specialist", ["analysis"])
    assert agent.handler is None
    assert agent.status == "available"
