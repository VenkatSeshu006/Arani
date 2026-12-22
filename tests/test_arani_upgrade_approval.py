import pytest

from core.agent import AraniAgent
from tools.developer_tools import DeveloperTools
from tools.filesystem import AraniFilesystem
from tools.filesystem import WorkspaceViolationError
from tools.arani_upgrade_tools import AraniUpgradeTools


def make_agent(arani_root, workspace_root, callback=None):
    agent = AraniAgent.__new__(AraniAgent)
    agent.arani_root = arani_root.resolve()
    agent.arani_workspace_root = (arani_root / "workspace" / "projects").resolve()
    agent.workspace_root = str(workspace_root)
    agent.arani_upgrade_approval_callback = callback
    return agent


def test_source_change_requires_explicit_approval(tmp_path):
    arani_root = tmp_path / "Arani"
    source = arani_root / "core" / "agent.py"
    agent = make_agent(arani_root, arani_root)

    with pytest.raises(PermissionError, match="direct user approval"):
        agent._authorize_arani_upgrade("safe_write_file", {
            "relative_path": "core/agent.py",
            "content": "proposed change",
        })

    assert not source.exists()


def test_approved_source_change_calls_user_gate(tmp_path):
    arani_root = tmp_path / "Arani"
    calls = []
    agent = make_agent(
        arani_root,
        arani_root,
        callback=lambda *args: calls.append(args) or True,
    )
    arguments = {"relative_path": "core/agent.py", "content": "approved proposal"}

    agent._authorize_arani_upgrade("safe_write_file", arguments)

    assert len(calls) == 1
    assert calls[0][1] == (arani_root / "core" / "agent.py").resolve()


def test_source_change_is_rejected_if_target_changes_during_approval(tmp_path):
    arani_root = tmp_path / "Arani"
    source = arani_root / "core" / "agent.py"
    source.parent.mkdir(parents=True)
    source.write_text("original", encoding="utf-8")

    def change_during_prompt(*args):
        source.write_text("changed while approval was pending", encoding="utf-8")
        return True

    agent = make_agent(arani_root, arani_root, callback=change_during_prompt)

    with pytest.raises(PermissionError, match="changed while approval was pending"):
        agent._authorize_arani_upgrade("safe_write_file", {
            "relative_path": "core/agent.py",
            "content": "reviewed proposal",
        })

    assert source.read_text(encoding="utf-8") == "changed while approval was pending"


def test_approval_can_authorize_new_source_file_creation(tmp_path):
    arani_root = tmp_path / "Arani"
    calls = []
    agent = make_agent(
        arani_root,
        arani_root,
        callback=lambda *args: calls.append(args) or True,
    )
    arguments = {
        "relative_path": "core/new_module.py",
        "content": "approved = True",
    }

    expected_state = agent._authorize_arani_upgrade("safe_write_file", arguments)
    result = DeveloperTools(AraniFilesystem(str(arani_root))).safe_write_file(
        **arguments,
        expected_current_sha256=expected_state,
    )

    assert len(calls) == 1
    assert result["status"] == "success"
    assert result["verified"] is True
    assert (arani_root / "core" / "new_module.py").read_text(encoding="utf-8") == "approved = True"


def test_file_changed_after_approval_is_not_overwritten(tmp_path):
    arani_root = tmp_path / "Arani"
    source = arani_root / "core" / "agent.py"
    source.parent.mkdir(parents=True)
    source.write_text("reviewed original", encoding="utf-8")
    agent = make_agent(arani_root, arani_root, callback=lambda *args: True)
    arguments = {
        "relative_path": "core/agent.py",
        "content": "approved = True",
    }

    expected_state = agent._authorize_arani_upgrade("safe_write_file", arguments)
    source.write_text("concurrent external change", encoding="utf-8")
    writer = DeveloperTools(AraniFilesystem(str(arani_root)))

    with pytest.raises(RuntimeError, match="File changed after approval"):
        writer.safe_write_file(
            **arguments,
            expected_current_sha256=expected_state,
        )

    assert source.read_text(encoding="utf-8") == "concurrent external change"


def test_user_workspace_projects_do_not_require_arani_upgrade_approval(tmp_path):
    arani_root = tmp_path / "Arani"
    agent = make_agent(arani_root, arani_root / "workspace" / "projects")

    agent._authorize_arani_upgrade("safe_write_file", {
        "relative_path": "my-project/main.py",
        "content": "task change",
    })


def test_non_mutating_action_does_not_request_upgrade_approval(tmp_path):
    arani_root = tmp_path / "Arani"
    agent = make_agent(arani_root, arani_root)

    agent._authorize_arani_upgrade("read_file", {"relative_path": "core/agent.py"})


def test_source_specific_upgrade_tool_is_reachable_only_through_approval(tmp_path):
    arani_root = tmp_path / "Arani"
    target = arani_root / "core" / "new_module.py"
    agent = make_agent(
        arani_root,
        arani_root / "workspace" / "projects",
        callback=lambda action, path, arguments: action == "safe_write_arani_source",
    )
    tool = AraniUpgradeTools(arani_root)
    arguments = {
        "relative_path": "core/new_module.py",
        "content": "value = 'approved'\n",
    }

    reviewed_state = agent._authorize_arani_upgrade("safe_write_arani_source", arguments)
    result = tool.safe_write_arani_source(
        **arguments,
        expected_current_sha256=reviewed_state,
    )

    assert result["verified"] is True
    assert target.read_text(encoding="utf-8") == "value = 'approved'\n"


def test_source_specific_upgrade_tool_denies_write_without_callback(tmp_path):
    arani_root = tmp_path / "Arani"
    agent = make_agent(
        arani_root,
        arani_root / "workspace" / "projects",
    )
    with pytest.raises(PermissionError, match="direct user approval"):
        agent._authorize_arani_upgrade("safe_write_arani_source", {
            "relative_path": "core/agent.py",
            "content": "unapproved",
        })
    assert not (arani_root / "core" / "agent.py").exists()


def test_source_tool_rejects_configuration_and_path_traversal(tmp_path):
    tool = AraniUpgradeTools(tmp_path / "Arani")

    with pytest.raises(PermissionError, match="limited to Python source"):
        tool.resolve_target("config.yaml")
    with pytest.raises(WorkspaceViolationError):
        tool.resolve_target("../outside.py")
    with pytest.raises(PermissionError):
        tool.resolve_target("core/../config.py")


def test_candidate_validation_runs_proposed_source_in_temporary_copy(tmp_path):
    arani_root = tmp_path / "Arani"
    (arani_root / "core").mkdir(parents=True)
    (arani_root / "tests").mkdir()
    source = arani_root / "core" / "value.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    (arani_root / "tests" / "test_value.py").write_text(
        "from core.value import VALUE\n\ndef test_candidate_value():\n    assert VALUE == 2\n",
        encoding="utf-8",
    )

    result = AraniUpgradeTools(arani_root).validate_arani_source_candidate(
        "core/value.py", "VALUE = 2\n", "tests/test_value.py"
    )

    assert result["success"] is True
    assert result["path"] == "core/value.py"
    assert "PYTEST STATUS: PASSED" in result["test_output"]
    assert "temporary copy" in result["note"]
    assert source.read_text(encoding="utf-8") == "VALUE = 1\n"


def test_candidate_validation_rejects_test_targets_outside_tests(tmp_path):
    tool = AraniUpgradeTools(tmp_path / "Arani")

    with pytest.raises(PermissionError, match="inside Arani/tests"):
        tool.validate_arani_source_candidate("core/change.py", "value = 1\n", "core/agent.py")


def test_agent_requires_candidate_validation_before_requesting_source_approval(tmp_path, monkeypatch):
    import core.agent as agent_module
    from tools.project_discovery import ProjectDiscovery

    source = tmp_path / "core" / "change.py"
    source.parent.mkdir(parents=True)
    source.write_text("original = True\n", encoding="utf-8")
    executions = []
    approvals = []

    class FakeLLM:
        def __init__(self):
            self.first = True

        def generate(self, **kwargs):
            if self.first:
                self.first = False
                return '{"action":"safe_write_arani_source","arguments":{"relative_path":"core/change.py","content":"updated = True\\n"}}'
            return '{"action":"finish","answer":"The change is complete."}'

    class FakeRegistry:
        def list_tools(self):
            return [
                {"name": "safe_write_arani_source", "description": "Write Arani source"},
                {"name": "validate_arani_source_candidate", "description": "Test candidate"},
            ]

        def execute(self, name, arguments):
            executions.append(name)
            raise AssertionError("Source write must be gated before execution")

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLM)
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(ProjectDiscovery, "resolve", lambda self, task: None)
    agent = AraniAgent(max_steps=2, arani_upgrade_approval_callback=lambda *args: approvals.append(args) or True)
    agent.registry = FakeRegistry()
    agent.arani_root = tmp_path.resolve()
    agent.arani_workspace_root = (tmp_path / "workspace" / "projects").resolve()

    agent._run_loop("Improve Arani code")

    assert executions == []
    assert approvals == []
    assert source.read_text(encoding="utf-8") == "original = True\n"


def test_arani_pytest_cannot_escape_tests_directory(tmp_path):
    tool = AraniUpgradeTools(tmp_path / "Arani")
    with pytest.raises(PermissionError, match="inside the tests directory"):
        tool.run_arani_pytest("tests/../core/agent.py")


def test_tool_allowlist_hides_unapproved_tools():
    class Registry:
        def list_tools(self):
            return [{"name": "read_file"}, {"name": "safe_write_file"}]

    agent = AraniAgent.__new__(AraniAgent)
    agent.registry = Registry()
    agent.allowed_tools = {"read_file"}

    assert agent._available_tool_specs() == [{"name": "read_file"}]


def test_research_task_does_not_expose_mutating_tools_to_page_content():
    class Registry:
        def list_tools(self):
            return [
                {"name": "web_search"},
                {"name": "read_file"},
                {"name": "safe_write_file"},
                {"name": "create_directory"},
                {"name": "run_pytest"},
                {"name": "manage_scheduled_task", "description": "Schedule control"},
            ]

    agent = AraniAgent.__new__(AraniAgent)
    agent.registry = Registry()
    agent.allowed_tools = None

    names = {tool["name"] for tool in agent._available_tool_specs("Research current API guidance")}

    assert names == {"web_search", "read_file"}


def test_user_requested_report_write_keeps_developer_tools_available():
    class Registry:
        def list_tools(self):
            return [{"name": "safe_write_file"}, {"name": "run_pytest"}]

    agent = AraniAgent.__new__(AraniAgent)
    agent.registry = Registry()
    agent.allowed_tools = None

    names = {tool["name"] for tool in agent._available_tool_specs(
        "Research current API guidance and write a report in my project"
    )}

    assert "safe_write_file" in names


def test_schedule_management_is_not_exposed_during_research():
    class Registry:
        def list_tools(self):
            return [{"name": "manage_scheduled_task", "description": "manage jobs"}]

    agent = AraniAgent.__new__(AraniAgent)
    agent.registry = Registry()
    agent.allowed_tools = None

    assert agent._available_tool_specs("Research task automation approaches") == []


def test_schedule_request_exposes_only_its_authorized_operation():
    class Registry:
        def list_tools(self):
            return [{"name": "manage_scheduled_task", "description": "manage jobs"}]

    agent = AraniAgent.__new__(AraniAgent)
    agent.registry = Registry()
    agent.allowed_tools = None

    tool = agent._available_tool_specs("What scheduled tasks do I have?")[0]
    assert "only these operations are authorized: list" in tool["description"]


def test_scheduler_operation_is_restricted_to_user_request():
    task = "What scheduled tasks do I have?"
    AraniAgent._authorize_scheduler_operation(task, {"operation": "list"})

    with pytest.raises(PermissionError, match="not explicitly requested"):
        AraniAgent._authorize_scheduler_operation(task, {"operation": "cancel"})
