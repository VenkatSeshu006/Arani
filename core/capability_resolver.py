"""Permission-guided capability learning & gap resolution when Arani hits unknown tasks."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.feature_integration import FeatureIntegrationStore
from skills.manager import SkillManager


class CapabilityGapResolver:
    """
    When Arani cannot complete a task cleanly (status 'unsupported', 'failed', or 'incomplete'),
    diagnose the gap and apply user-approved learning or feature integration.
    """

    def __init__(self, arani_root: str | Path | None = None):
        self.arani_root = Path(arani_root) if arani_root else Path(__file__).resolve().parents[1]

    def diagnose(self, task: str, result: Any) -> dict[str, Any]:
        status = result.get("status") if isinstance(result, dict) else "unknown"
        summary_text = str(result)
        lower = f"{task} {summary_text}".lower()

        suggested_kind = "playbook"
        proposal = "Teach Arani the exact workflow steps so it remembers this as a reusable Skill playbook."
        if any(tok in lower for tok in ("telegram", "whatsapp", "slack", "discord", "email", "calendar", "api", "integration", "unsupported")):
            suggested_kind = "feature_integration"
            proposal = "Create a tracked per-feature integration plan so you can approve and wire this external capability safely."

        return {
            "needs_learning": status in {"unsupported", "failed", "incomplete", "planning_failed"},
            "status": status,
            "suggested_kind": suggested_kind,
            "proposal": proposal,
        }

    def apply_user_teaching(
        self,
        *,
        name: str,
        task: str,
        instructions: str,
        approved: bool,
    ) -> dict[str, Any]:
        if not approved:
            return {"saved": False, "reason": "Permission denied by user."}
        sm = SkillManager(self.arani_root / "skills" / "library")
        return sm.create_skill(
            name=name,
            description=f"User-taught capability for: {' '.join(task.split())[:120]}",
            instructions=instructions,
            tags=["user_taught", "adaptive"],
        )

    def create_gap_integration_plan(
        self,
        *,
        source_ref: str,
        goal: str,
        feature_name: str,
        approved: bool,
    ) -> dict[str, Any]:
        if not approved:
            return {"created": False, "reason": "Permission denied by user."}
        store = FeatureIntegrationStore(self.arani_root / "data" / "arani_integrations.db")
        plan = store.create_plan(
            source_ref=source_ref,
            title=goal[:100],
            summary=goal,
            features=[{"name": feature_name, "description": goal}],
        )
        return {"created": True, "plan": plan}
