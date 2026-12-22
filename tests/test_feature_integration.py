"""Tests for Open-Source Feature Integration planner, per-feature approval, and scoping."""

import pytest

from core.agent import AraniAgent
from core.feature_integration import FeatureIntegrationStore, OpenSourceFeaturePlanner
from core.workflow_evidence import user_authorized_integration_operations


def test_feature_integration_store_per_feature_approval_lifecycle(tmp_path):
    store = FeatureIntegrationStore(tmp_path / "integrations.db")
    plan = store.create_plan(
        source_ref="oss-lib",
        title="Integrate OSS features",
        summary="Adopt two features safely.",
        features=[
            {"name": "Feature A", "description": "Add AST search", "target_files": ["tools/codebase.py"]},
            {"name": "Feature B", "description": "Add telemetry", "target_files": ["ui/telemetry.py"]},
        ],
        license_info="MIT",
    )

    assert plan["status"] == "awaiting_approvals"
    assert all(f["status"] == "pending_approval" for f in plan["features"])

    f1, f2 = plan["features"]
    decided1 = store.decide_feature(plan["plan_id"], f1["feature_id"], approved=True, note="Looks safe")
    assert decided1["status"] == "approved"

    decided2 = store.decide_feature(plan["plan_id"], f2["feature_id"], approved=False, note="Not needed")
    assert decided2["status"] == "rejected"

    updated1 = store.update_feature_execution(plan["plan_id"], f1["feature_id"], "applied", "Implemented & tested")
    assert updated1["status"] == "applied"

    final_plan = store.get_plan(plan["plan_id"])
    assert final_plan["status"] == "completed"


def test_inspect_staged_opensource_repo_and_block_remote_without_network(tmp_path):
    ws = tmp_path / "workspace"
    repo = ws / "sample-oss"
    repo.mkdir(parents=True)
    (repo / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (repo / "README.md").write_text("# Sample OSS\nUseful utilities.\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("pydantic>=2.0\n", encoding="utf-8")

    store = FeatureIntegrationStore(tmp_path / "integrations.db")
    planner = OpenSourceFeaturePlanner(ws, store)

    with pytest.raises(PermissionError, match="allow_network"):
        planner.inspect_source("https://github.com/example/repo", allow_network=False)

    info = planner.inspect_source("sample-oss", allow_network=False)
    assert info["kind"] == "workspace_repo"
    assert "MIT" in info["license_info"]
    assert "pydantic" in info["dependencies"]
    assert info["content_is_untrusted"] is True


def test_integration_tool_is_scoped_to_explicit_requests():
    class Registry:
        def list_tools(self):
            return [
                {"name": "read_file", "description": "Read"},
                {"name": "manage_feature_integration", "description": "Integrate features"},
            ]

    agent = AraniAgent.__new__(AraniAgent)
    agent.registry = Registry()
    agent.allowed_tools = None

    research_tools = {t["name"] for t in agent._available_tool_specs("Research Python AST libraries")}
    assert research_tools == {"read_file"}

    integ_tools = {
        t["name"]
        for t in agent._available_tool_specs("Create an integration plan for open-source repo sample-oss")
    }
    assert "manage_feature_integration" in integ_tools
    assert "approve" not in user_authorized_integration_operations("List integration plans")
    assert "decide_feature" in user_authorized_integration_operations("Approve feature 1 in integration plan")
