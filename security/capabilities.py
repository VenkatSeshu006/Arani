"""RBAC capability policy for fine-grained agent tool permissions.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


def _glob_match(pattern: str, text: str) -> bool:
    if pattern == "*" or pattern == text:
        return True
    parts = pattern.split("*")
    if len(parts) == 1:
        return False
    pos = 0
    for idx, part in enumerate(parts):
        if not part:
            continue
        found = text.find(part, pos)
        if found < 0 or (idx == 0 and found != 0):
            return False
        pos = found + len(part)
    return not parts[-1] or text.endswith(parts[-1])


class Capability(str, Enum):
    FILE_READ = "file:read"
    FILE_WRITE = "file:write"
    NETWORK_FETCH = "network:fetch"
    CODE_EXECUTE = "code:execute"
    MEMORY_READ = "memory:read"
    MEMORY_WRITE = "memory:write"
    CHANNEL_SEND = "channel:send"
    TOOL_INVOKE = "tool:invoke"
    SCHEDULE_CREATE = "schedule:create"
    SYSTEM_ADMIN = "system:admin"


@dataclass(slots=True)
class CapabilityGrant:
    capability: str
    pattern: str = "*"


@dataclass(slots=True)
class AgentPolicy:
    agent_id: str
    grants: list[CapabilityGrant] = field(default_factory=list)
    deny: list[str] = field(default_factory=list)


class CapabilityPolicy:
    """Case-sensitive wildcard (`*`) RBAC policy with optional default-deny."""

    def __init__(self, *, default_deny: bool = False) -> None:
        self._policies: dict[str, AgentPolicy] = {}
        self._default_deny = default_deny

    def grant(self, agent_id: str, capability: str, pattern: str = "*") -> None:
        pol = self._policies.setdefault(agent_id, AgentPolicy(agent_id=agent_id))
        pol.grants.append(CapabilityGrant(capability=capability, pattern=pattern))

    def deny(self, agent_id: str, capability: str) -> None:
        pol = self._policies.setdefault(agent_id, AgentPolicy(agent_id=agent_id))
        pol.deny.append(capability)

    def check(self, agent_id: str, capability: str, resource: str = "*") -> bool:
        pol = self._policies.get(agent_id)
        if pol is None:
            return not self._default_deny
        if any(_glob_match(d, capability) for d in pol.deny):
            return False
        if any(_glob_match(g.capability, capability) and _glob_match(g.pattern, resource) for g in pol.grants):
            return True
        return not self._default_deny
