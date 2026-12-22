"""Deterministic Governance Middleware hooks (zero LLM calls)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.budget import Budget


@dataclass
class GovernanceDecision:
    allowed: bool
    reason: str = ""


class GovernanceMiddleware:
    """Deterministic pre-dispatch, post-step, and pre-finish policy & budget hooks."""

    HIGH_RISK_KEYWORDS = ("rm -rf", "format ", "del /f", "drop table", "shutdown")

    def __init__(self, policies: dict[str, Any] | None = None):
        self.policies = dict(policies or {})
        self.blocked_agents = {str(a).lower() for a in self.policies.get("blocked_agents", [])}
        self.require_approval_for_high_risk = bool(
            self.policies.get("require_approval_for_high_risk", True)
        )
        self.audit_log: list[dict[str, Any]] = []

    def pre_dispatch(
        self,
        agent_name: str,
        task: str,
        context: dict[str, Any] | None = None,
        budget: Budget | None = None,
    ) -> GovernanceDecision:
        if agent_name.lower() in self.blocked_agents:
            return self._record("pre_dispatch", agent_name, False, f"Agent '{agent_name}' is blocked by policy.")
        b = budget or Budget.from_context(context)
        if b is not None and b.exhausted():
            return self._record("pre_dispatch", agent_name, False, "Execution budget exhausted before dispatch.")
        if self.require_approval_for_high_risk:
            low = (task or "").lower()
            if any(kw in low for kw in self.HIGH_RISK_KEYWORDS) and not (context or {}).get("approved_high_risk"):
                return self._record("pre_dispatch", agent_name, False, "High-risk operation requires explicit approval.")
        return self._record("pre_dispatch", agent_name, True, "ok")

    def post_step(
        self,
        agent_name: str,
        tool_name: str,
        status: str,
        budget: Budget | None = None,
    ) -> GovernanceDecision:
        if budget is not None and budget.exhausted():
            return self._record("post_step", agent_name, False, f"Budget exhausted after {tool_name}.")
        if status == "blocked_loop":
            return self._record("post_step", agent_name, False, f"Loop detected on {tool_name}.")
        return self._record("post_step", agent_name, True, "ok")

    def pre_finish(
        self,
        agent_name: str,
        *,
        verified: bool = True,
        budget: Budget | None = None,
    ) -> GovernanceDecision:
        if not verified:
            return self._record("pre_finish", agent_name, False, "Completion verification did not pass.")
        if budget is not None and budget.remaining_seconds() <= 0:
            return self._record("pre_finish", agent_name, False, "Time budget expired before finish.")
        return self._record("pre_finish", agent_name, True, "ok")

    def _record(self, hook: str, agent_name: str, allowed: bool, reason: str) -> GovernanceDecision:
        self.audit_log.append({
            "hook": hook,
            "agent": agent_name,
            "allowed": allowed,
            "reason": reason,
        })
        return GovernanceDecision(allowed=allowed, reason=reason)
