import pytest
from tools.developer_workflow import DeveloperWorkflow


def test_workflow_for_bug_fix():
    result = DeveloperWorkflow.create_developer_workflow("Fix authentication crash")
    assert result["task_type"] == "bug_fix"
    assert result["workflow"][3]["required"] is True
    assert result["workflow"][0]["tool"] == "analyze_codebase"


def test_workflow_for_feature():
    result = DeveloperWorkflow.create_developer_workflow("Add a dashboard feature")
    assert result["task_type"] == "feature_or_development"
    assert len(result["workflow"]) >= 8
    assert result["execution_performed"] is False


def test_workflow_for_testing_task():
    result = DeveloperWorkflow.create_developer_workflow("Improve pytest coverage")
    assert result["task_type"] == "testing"
    assert "Prioritize test layout" in result["workflow"][4]["purpose"]


def test_workflow_for_refactor():
    result = DeveloperWorkflow.create_developer_workflow("Refactor API module")
    assert result["task_type"] == "refactoring"
    assert "Preview refactoring" in result["workflow"][5]["purpose"]


def test_workflow_rejects_empty_task():
    with pytest.raises(ValueError):
        DeveloperWorkflow.create_developer_workflow("")


def test_workflow_has_checkpoints_and_acceptance_criteria():
    result = DeveloperWorkflow.create_developer_workflow("Build API endpoint")
    assert result["checkpoints"]
    assert result["acceptance_criteria"]
    assert result["workflow"][-1]["phase"] == "Final Review"
