"""Verification tests for WriterAgent and per-agent AgentDirectoryStore."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from agents.orchestrator_agent import OrchestratorAgent
from agents.writer_agent import WriterAgent
from core.agent_store import AgentDirectoryStore
from core.task_delegator import TaskDelegator


class _FakeRunner:
    def __init__(self, status: str | None = "completed", result: str = "drafted"):
        self.last_task_status = status
        self.result = result
        self.calls: list[tuple[str, dict | None]] = []

    def run(self, task: str, context: dict | None = None):
        self.calls.append((task, context))
        return self.result


def test_writer_agent_metadata_tools_and_run():
    agent = WriterAgent()
    assert agent.name == "WriterAgent"
    assert agent.capabilities == ("writing", "documentation", "drafting")
    expected_tools = {
        "list_files",
        "read_file",
        "read_file_range",
        "inspect_file",
        "preview_file_change",
        "safe_write_file",
        "patch_file",
        "create_directory",
        "create_html_report",
        "create_docx_document",
        "create_pptx_presentation",
        "create_xlsx_workbook",
        "analyze_xlsx",
        "document_create_presentation",
        "document_add_title_slide",
        "document_add_text_slide",
        "document_save_presentation",
        "extract_docx_text",
        "extract_pptx_text",
    }
    assert agent.ALLOWED_TOOLS == expected_tools

    runner = _FakeRunner(status="completed", result="Report drafted successfully")
    writer = WriterAgent(agent_factory=lambda: runner)
    ctx = {"audience": "engineering"}
    output = writer.run("Draft architecture overview", context=ctx)

    assert runner.calls == [("Draft architecture overview", ctx)]
    assert output == {
        "agent": "WriterAgent",
        "task": "Draft architecture overview",
        "status": "completed",
        "verified": True,
        "result": "Report drafted successfully",
        "tool_evidence": [],
        "context": ctx,
    }


def test_orchestrator_registry_and_task_delegator_route_to_writer():
    registry = OrchestratorAgent._create_execution_registry()
    registered = registry.get("WriterAgent")
    assert registered is not None
    assert "writing" in registered.capabilities

    delegator = TaskDelegator(registry)
    plan = SimpleNamespace(
        steps=[
            SimpleNamespace(step_number=1, description="Write API guide", action="write"),
            SimpleNamespace(step_number=2, description="Draft release notes", action="writer"),
        ]
    )
    delegation = delegator.delegate(plan)

    assert delegation.is_complete
    assert len(delegation.assignments) == 2
    assert [a.agent_name for a in delegation.assignments] == ["WriterAgent", "WriterAgent"]
    assert [a.capability for a in delegation.assignments] == ["writing", "writing"]


def test_agent_store_initializes_isolates_and_rejects_traversal(tmp_path: Path):
    store_a = AgentDirectoryStore("WriterAgent", base_dir=tmp_path)
    store_b = AgentDirectoryStore("ResearchAgent", base_dir=tmp_path)

    dir_a = store_a.ensure_initialized()
    assert dir_a == (tmp_path / "WriterAgent").resolve()
    assert (dir_a / "SOUL.md").is_file()
    assert (dir_a / "AGENTS.md").is_file()
    assert (dir_a / "models.json").is_file()
    assert (dir_a / "auth.json").is_file()

    store_a.set_model_config({"model": "gpt-4.1"})
    store_b.set_model_config({"model": "claude-3-7"})
    assert store_a.get_model_config() == {"model": "gpt-4.1"}
    assert store_b.get_model_config() == {"model": "claude-3-7"}

    store_a.set_auth_profile("openai", {"token": "writer-secret"})
    assert store_a.get_auth_profile("openai") == {"token": "writer-secret"}
    assert store_b.get_auth_profile("openai") is None

    for bad_id in ("../escape", "..\\escape", "a/b", "a\\b", "..", ".", ".hidden", ""):
        with pytest.raises(ValueError):
            AgentDirectoryStore(bad_id, base_dir=tmp_path)


def test_base_agent_get_agent_store_with_base_dir(tmp_path: Path):
    writer = WriterAgent()
    store = writer.get_agent_store(base_dir=tmp_path)
    store.ensure_initialized()

    assert store.agent_dir == (tmp_path / "WriterAgent").resolve()
    assert store.soul_path.is_file()
    assert store.agents_path.is_file()
