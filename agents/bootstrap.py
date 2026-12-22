"""Central bootstrap for Arani's agent ecosystem."""

from core.agent_registry import AgentRegistry


def _create_execution_agents(
    arani_agent_options=None,
    scoped_agent_factory=None,
):
    from agents.research_agent import ResearchAgent
    from agents.developer_agent import DeveloperAgent
    from agents.tester_agent import TestAgent
    from agents.data_agent import DataAgent
    from agents.writer_agent import WriterAgent
    from agents.verifier_agent import VerifierAgent

    options = dict(arani_agent_options or {})
    agent_roles = [
        (ResearchAgent, "research"),
        (DataAgent, "research"),
        (DeveloperAgent, "coder"),
        (WriterAgent, "research"),
        (TestAgent, "coder"),
        (VerifierAgent, None),
    ]
    agents = []
    for agent_cls, role in agent_roles:
        agent = agent_cls()
        if scoped_agent_factory is not None and role is not None:
            agent.agent_factory = lambda a=agent, cls=agent_cls, r=role: scoped_agent_factory(
                cls.ALLOWED_TOOLS,
                {"agent_store": a.get_agent_store(), **options, "role": r},
            )
        agents.append(agent)

    try:
        from agents.vision_agent import VisionAgent
        agents.append(VisionAgent())
    except Exception:
        pass  # Vision support is optional when desktop dependencies are unavailable.

    from agents.governance_agent import GovernanceDeepAgent
    from agents.deep_research_agent import DeepResearchAgent
    from agents.deep_engineering_agent import DeepEngineeringAgent
    from agents.specialists.catalog import create_specialist_agents
    agents.extend([
        GovernanceDeepAgent(),
        DeepResearchAgent(),
        DeepEngineeringAgent(),
    ])
    agents.extend(create_specialist_agents())

    return agents


def _register_agents(registry: AgentRegistry, agents) -> None:
    for agent in agents:
        registry.register(
            name=agent.name,
            description=agent.description,
            capabilities=agent.capabilities,
            handler=agent.run,
        )


def create_execution_registry(
    arani_agent_options=None,
    scoped_agent_factory=None,
) -> AgentRegistry:
    """Create the registry used by the orchestrator to execute delegated work."""
    registry = AgentRegistry()
    _register_agents(
        registry,
        _create_execution_agents(arani_agent_options, scoped_agent_factory),
    )
    return registry


def create_agent_registry() -> AgentRegistry:
    """Instantiate and register Arani's built-in agents."""

    registry = AgentRegistry()
    from agents.orchestrator_agent import OrchestratorAgent
    from agents.planner_agent import PlannerAgent

    _register_agents(
        registry,
        [
            OrchestratorAgent(),
            PlannerAgent(),
        ],
    )
    _register_agents(registry, _create_execution_agents())
    return registry
