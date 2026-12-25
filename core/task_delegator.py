"""Arani Task Delegator — deterministic plan-to-agent assignment."""

from dataclasses import dataclass, field
from typing import Any

from core.agent_registry import AgentRegistry


ACTION_CAPABILITY_MAP = {
    "research": "research",
    "deep_research": "deep_research",
    "analyze_data": "data_analysis",
    "implementation": "development",
    "deep_engineering": "deep_engineering",
    "inspect": "development",
    "write": "writing",
    "writer": "writing",
    "test": "testing",
    "verify": "verification",
    "agent_governance": "agent_governance",
    "desktop": "desktop_automation",
    "vision": "desktop_automation",
    "web_automation": "web_automation",
}

PREFERRED_AGENT_BY_ACTION = {
    "research": "ResearchAgent",
    "deep_research": "deep_researcher",
    "analyze_data": "DataAgent",
    "implementation": "DeveloperAgent",
    "deep_engineering": "deep_engineer",
    "inspect": "DeveloperAgent",
    "write": "WriterAgent",
    "writer": "WriterAgent",
    "test": "TestAgent",
    "verify": "VerifierAgent",
    "agent_governance": "governance_supervisor",
    "desktop": "VisionAgent",
    "vision": "VisionAgent",
}


@dataclass
class TaskAssignment:
    step_number: int
    description: str
    action: str
    agent_name: str
    capability: str
    depends_on: list[int] = field(default_factory=list)
    output_schema: dict[str, Any] | None = None
    expected_outputs: list[str] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)


@dataclass
class DelegationResult:
    assignments: list[TaskAssignment]
    unassigned: list[dict[str, Any]]

    @property
    def is_complete(self) -> bool:
        return not self.unassigned


class TaskDelegator:
    """Assigns plan steps to available agents based on declared capabilities."""

    def __init__(self, registry: AgentRegistry):
        self.registry = registry

    def delegate(self, plan: Any, budget: Any = None) -> DelegationResult:
        assignments = []
        unassigned = []
        _DEEP_AGENTS = {"deep_engineer", "deep_researcher", "governance_supervisor"}
        _DEEP_FALLBACK = {
            "deep_engineering": ("implementation", "development", "DeveloperAgent"),
            "deep_research": ("research", "research", "ResearchAgent"),
        }

        for step in plan.steps:
            action = step.action.strip().lower()
            capability = ACTION_CAPABILITY_MAP.get(action)
            if budget is not None and action in {"deep_engineering", "deep_research", "agent_governance"}:
                target_deep = PREFERRED_AGENT_BY_ACTION.get(action, "")
                if target_deep in _DEEP_AGENTS and hasattr(budget, "allow_deep_agent") and not budget.allow_deep_agent(target_deep):
                    if action in _DEEP_FALLBACK:
                        action, capability, _ = _DEEP_FALLBACK[action]

            if capability is None:
                unassigned.append({
                    "step_number": step.step_number,
                    "description": step.description,
                    "action": step.action,
                    "reason": (
                        step.description.strip() or "Required capability is unavailable."
                        if action == "unsupported" and isinstance(step.description, str)
                        else f"Unsupported action: {action}"
                    ),
                })
                continue

            candidates = self.registry.get_by_capability(capability)

            if not candidates:
                unassigned.append({
                    "step_number": step.step_number,
                    "description": step.description,
                    "action": step.action,
                    "reason": f"No available agent has capability: {capability}",
                })
                continue

            preferred_name = PREFERRED_AGENT_BY_ACTION.get(action, "").casefold()
            preferred = next(
                (agent for agent in candidates if agent.name.casefold() == preferred_name),
                None,
            )
            if preferred is not None:
                agent = preferred
            elif len(candidates) == 1:
                agent = candidates[0]
            else:
                unassigned.append({
                    "step_number": step.step_number,
                    "description": step.description,
                    "action": step.action,
                    "reason": (
                        f"Multiple agents match capability '{capability}' and no "
                        "explicit action-to-agent preference is configured."
                    ),
                })
                continue

            assignments.append(TaskAssignment(
                step_number=step.step_number,
                description=step.description,
                action=step.action,
                agent_name=agent.name,
                capability=capability,
                depends_on=list(getattr(step, "depends_on", []) or []),
                expected_outputs=list(getattr(step, "expected_outputs", []) or []),
                acceptance_criteria=list(getattr(step, "acceptance_criteria", []) or []),
            ))

        return DelegationResult(
            assignments=assignments,
            unassigned=unassigned,
        )


# Zero-LLM proactive delegation mapping (5 core subagent roles -> Arani agents).
PROACTIVE_ROLES: dict[str, dict[str, Any]] = {
    "scout": {"agent": "ResearchAgent", "action": "research", "pattern": r"\b(research|search online|compare|latest news|find out|look up)\b"},
    "builder": {"agent": "DeveloperAgent", "action": "implementation", "pattern": r"\b(build|code|implement|debug|fix|refactor|script|endpoint|test|pytest)\b"},
    "writer": {"agent": "WriterAgent", "action": "write", "pattern": r"\b(write|draft|compose)\b.{0,40}\b(essay|report|article|email|letter|post|slides?|deck|doc|proposal|summary|blog)\b"},
    "reviewer": {"agent": "VerifierAgent", "action": "verify", "pattern": r"\b(review|proofread|audit|double.?check|look over|verify)\b"},
    "tidier": {"agent": "DeveloperAgent", "action": "inspect", "pattern": r"\b(tidy|organi[sz]e|rename|clean up|sort)\b.{0,40}\b(files?|folders?|downloads|desktop|photos)\b"},
}

_CHITCHAT_RE_CACHE = None


def suggest_subagent(text: str, *, mode: str = "auto") -> dict[str, str] | None:
    """Suggest one of the 5 core subagent roles without an LLM call (or None in 'ask' mode / chit-chat)."""
    import re

    if mode != "auto":
        return None
    t = str(text or "").strip()
    if not t or len(t.split()) < 3:
        return None
    if re.search(r"\b(click|double.?click|scroll|screenshot|on my screen|on my desktop)\b", t, re.I):
        return None
    for role in ("reviewer", "tidier", "writer", "scout", "builder"):
        spec = PROACTIVE_ROLES[role]
        if re.search(spec["pattern"], t, re.I):
            return {"role": role, "agent": spec["agent"], "action": spec["action"]}
    return None
