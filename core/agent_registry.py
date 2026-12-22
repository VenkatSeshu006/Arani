"""Arani Agent Registry — agent discovery and capability metadata."""

from dataclasses import dataclass
from typing import Any, Callable


VALID_STATUSES = {"available", "unavailable", "disabled"}


class AgentNotFoundError(Exception):
    """Raised when an agent cannot be found in the registry."""


@dataclass
class AgentInfo:
    name: str
    description: str
    capabilities: tuple[str, ...]
    version: str = "1.0"
    status: str = "available"
    handler: Callable[..., Any] | None = None


class AgentRegistry:
    """Registry for discovering agents and their declared capabilities."""

    def __init__(self):
        self._agents: dict[str, AgentInfo] = {}

    def register(
        self,
        name: str,
        description: str,
        capabilities: list[str] | tuple[str, ...],
        handler: Callable[..., Any] | None = None,
        version: str = "1.0",
        status: str = "available",
    ) -> AgentInfo:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Agent name must be a non-empty string.")

        key = name.strip().lower()

        if key in self._agents:
            raise ValueError(f"Agent already registered: {name}")

        if not isinstance(description, str) or not description.strip():
            raise ValueError("Agent description must be a non-empty string.")

        if not isinstance(capabilities, (list, tuple)):
            raise TypeError("Capabilities must be a list or tuple.")

        normalized_capabilities = []
        for capability in capabilities:
            if not isinstance(capability, str) or not capability.strip():
                raise ValueError("Each capability must be a non-empty string.")
            capability = capability.strip().lower()
            if capability not in normalized_capabilities:
                normalized_capabilities.append(capability)

        if not normalized_capabilities:
            raise ValueError("An agent must declare at least one capability.")

        if status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid agent status '{status}'. "
                f"Valid statuses: {sorted(VALID_STATUSES)}"
            )

        if not isinstance(version, str) or not version.strip():
            raise ValueError("Agent version must be a non-empty string.")

        if handler is not None and not callable(handler):
            raise TypeError("Agent handler must be callable or None.")

        agent = AgentInfo(
            name=name.strip(),
            description=description.strip(),
            capabilities=tuple(normalized_capabilities),
            version=version.strip(),
            status=status,
            handler=handler,
        )

        self._agents[key] = agent
        return agent

    def get(self, name: str) -> AgentInfo:
        """Retrieve an agent by name, case-insensitively."""
        key = name.strip().lower()
        if key not in self._agents:
            raise AgentNotFoundError(f"Agent not found: {name}")
        return self._agents[key]

    def get_by_capability(
        self,
        capability: str,
        include_unavailable: bool = False,
    ) -> list[AgentInfo]:
        """Find agents declaring a capability."""
        capability = capability.strip().lower()

        return [
            agent
            for agent in self._agents.values()
            if capability in agent.capabilities
            and (include_unavailable or agent.status == "available")
        ]

    def list_agents(self, include_unavailable: bool = True) -> list[AgentInfo]:
        """List registered agents."""
        return [
            agent
            for agent in self._agents.values()
            if include_unavailable or agent.status == "available"
        ]

    def set_status(self, name: str, status: str) -> AgentInfo:
        """Change an agent's availability status."""
        if status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid agent status '{status}'. "
                f"Valid statuses: {sorted(VALID_STATUSES)}"
            )

        agent = self.get(name)
        agent.status = status
        return agent

    def unregister(self, name: str) -> AgentInfo:
        """Remove an agent from the registry."""
        key = name.strip().lower()
        if key not in self._agents:
            raise AgentNotFoundError(f"Agent not found: {name}")
        return self._agents.pop(key)
