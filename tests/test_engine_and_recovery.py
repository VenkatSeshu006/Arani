"""Tests for deterministic file routing, idempotent copy_path, AraniAgent finish-rejection recovery, and CLI Pi wiring."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from core.agent import AraniAgent
from core.router import AraniRouter
from tools.file_recipes import FileRecipes
from tools.filesystem import AraniFilesystem


def test_router_deterministic_file_task_skips_llm(monkeypatch):
    def _boom(*a, **kw):
        raise AssertionError("0.5B LLM should not be called for deterministic file tasks")

    monkeypatch.setattr("core.router.AraniLLM", _boom)
    res = AraniRouter().classify("Copy every file in _bench/file_005/project to _bench/file_005/backup")
    assert res["intent"] == "TASK"
    assert res["feature"] == "files"


def test_copy_path_idempotent_and_conflict_handling(tmp_path):
    fs = AraniFilesystem(workspace_root=str(tmp_path))
    recipes = FileRecipes(fs, approval_callback=lambda a, d: False)
    approved = FileRecipes(fs, approval_callback=lambda a, d: True)

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.txt").write_bytes(b"same")
    r1 = recipes.copy_path("src", "bak")
    assert r1["status"] == "success" and r1["copied"] == ["a.txt"]

    # Identical bytes -> already_up_to_date
    r2 = recipes.copy_path("src", "bak")
    assert r2["status"] == "success" and r2["already_up_to_date"] == ["a.txt"] and r2["copied"] == []

    # Different bytes -> conflict list, does NOT overwrite
    (tmp_path / "src" / "a.txt").write_bytes(b"changed")
    r3 = recipes.copy_path("src", "bak", overwrite=False)
    assert r3["status"] == "conflict" and len(r3["conflicts"]) == 1
    assert (tmp_path / "bak" / "a.txt").read_bytes() == b"same"

    # With overwrite=True and approval -> succeeds
    r4 = approved.copy_path("src", "bak", overwrite=True)
    assert r4["status"] == "success" and (tmp_path / "bak" / "a.txt").read_bytes() == b"changed"


def test_agent_finish_rejection_lists_failures_and_stops_after_two(tmp_path, monkeypatch):
    agent = AraniAgent.__new__(AraniAgent)
    agent.arani_root = tmp_path
    agent.workspace_root = str(tmp_path)
    agent.max_steps = 5
    agent.max_task_seconds = 60
    agent.minimum_successful_actions = 1
    agent.loop_repeat_limit = 3
    agent.block_on_unresolved_failures = True
    agent.mem_manager = None
    agent.mcp_manager = None
    agent.cancel_event = None
    agent.registry = SimpleNamespace(list_tools=lambda: [{"name": "read_file", "description": "Read", "args": "relative_path"}])
    agent._available_tool_specs = lambda *a, **kw: [{"name": "read_file", "description": "Read", "args": "relative_path"}]
    agent._completion_evidence = lambda *a, **kw: []
    agent._record_memory_action = lambda *a, **kw: None
    agent.last_tool_results = [{"tool": "read_file", "status": "failed", "error": "file not found: missing.txt"}]

    prompts_seen = []

    class _FakeLLM:
        def chat(self, *, messages, **kw):
            prompts_seen.append(messages[-1]["content"])
            return '{"action": "finish", "arguments": {"answer": "done"}}'

    agent.llm = _FakeLLM()
    monkeypatch.setattr("core.agent.ActionGuard.get_history", lambda self: [
        {"tool": "read_file", "status": "failed", "error": "file not found: missing.txt"}
    ])

    text, status = agent._run_loop("Read missing.txt")
    assert status == "incomplete"
    assert "read_file: file not found: missing.txt" in prompts_seen[1]
    assert "read_file: file not found: missing.txt" in text


def test_cli_non_code_task_uses_pi_runtime_when_configured():
    from pathlib import Path
    src = Path("arani.py").read_text(encoding="utf-8")
    assert "PiAgentRuntime(" in src
    assert "user_requested_code_change(text)" in src
    assert "runtime_name" in src
