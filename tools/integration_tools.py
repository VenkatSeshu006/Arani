"""User-facing tools for Open-Source Feature Integration planning and per-feature approval."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.feature_integration import FeatureIntegrationStore, OpenSourceFeaturePlanner


class IntegrationTools:
    """Manage open-source feature integration plans with per-feature approval gates."""

    def __init__(
        self,
        arani_root: str | Path,
        workspace_root: str | Path,
        allow_network: bool = False,
    ):
        self.arani_root = Path(arani_root).resolve()
        self.workspace_root = Path(workspace_root).resolve()
        self.allow_network = bool(allow_network)
        self.store = FeatureIntegrationStore(self.arani_root / "data" / "arani_integrations.db")

    def manage_feature_integration(
        self,
        operation: str,
        source_ref: str | None = None,
        goal: str | None = None,
        plan_id: str | None = None,
        feature_id: str | None = None,
        approved: bool | None = None,
        note: str = "",
        features: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        op = (operation or "").strip().lower()
        planner = OpenSourceFeaturePlanner(self.workspace_root, self.store)

        if op == "inspect_source":
            if not source_ref:
                raise ValueError("source_ref is required for inspect_source.")
            return planner.inspect_source(source_ref, allow_network=self.allow_network)

        if op == "create_plan":
            if not source_ref:
                raise ValueError("source_ref is required for create_plan.")
            plan = planner.create_plan_from_request(
                source_ref=source_ref,
                goal=goal or f"Integrate features from {source_ref}",
                requested_features=features,
                allow_network=self.allow_network,
            )
            return {
                "operation": "create_plan",
                "plan": plan,
                "next_step": (
                    "Review each feature in the plan and explicitly approve or reject it "
                    "before Arani implements any approved feature."
                ),
            }

        if op == "list_plans":
            return {"operation": "list_plans", "plans": self.store.list_plans()}

        if op == "get_plan":
            if not plan_id:
                raise ValueError("plan_id is required for get_plan.")
            plan = self.store.get_plan(plan_id)
            if plan is None:
                raise KeyError(f"Integration plan not found: {plan_id}")
            return {"operation": "get_plan", "plan": plan}

        if op == "decide_feature":
            if not plan_id or not feature_id or not isinstance(approved, bool):
                raise ValueError("plan_id, feature_id, and boolean approved are required.")
            feature = self.store.decide_feature(plan_id, feature_id, approved=approved, note=note)
            return {"operation": "decide_feature", "feature": feature}

        raise ValueError(
            "operation must be inspect_source, create_plan, list_plans, get_plan, or decide_feature."
        )
