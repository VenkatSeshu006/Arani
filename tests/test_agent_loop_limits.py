"""Tests for AraniAgent loop time/stall limits, history compaction, and coding tool scoping."""

from __future__ import annotations

import json
import time

import core.agent as agent_mod
from core.agent import AraniAgent
from tools.registry import ToolRegistry


def _make_agent(tmp_path, monkeypatch, llm, *, registry=None, max_steps=12, max_task_seconds=240):
    reg = registry or ToolRegistry()
    if "list_files" not in reg._tools:
        reg.register("list_files", "List files", lambda relative_path=".": ["[FILE] a.py"])
    if "read_file" not in reg._tools:
        reg.register("read_file", "Read file", lambda relative_path: "x" * 1200)
    if "safe_write_file" not in reg._tools:
        reg.register("safe_write_file", "Write file", lambda relative_path, content: "ok")
    if "web_search" not in reg._tools:
        reg.register("web_search", "Search web", lambda query: {"results": []})
    monkeypatch.setattr(agent_mod, "AraniLLM", lambda *a, **kw: llm)
    monkeypatch.setattr(agent_mod, "build_registry", lambda *a, **kw: reg)
    agent = AraniAgent(max_steps=max_steps)
    agent.llm = llm
    agent.registry = reg
    agent.workspace_root = str(tmp_path / "ws")
    agent.max_task_seconds = max_task_seconds
    return agent


def test_max_task_seconds_stops_with_incomplete_report(tmp_path, monkeypatch):
    calls = []

    class SlowLLM:
        def chat(self, messages, **kwargs):
            calls.append(messages)
            time.sleep(0.05)
            return json.dumps({"action": "list_files", "arguments": {"relative_path": "."}})

    agent = _make_agent(tmp_path, monkeypatch, SlowLLM(), max_steps=10, max_task_seconds=0.02)
    answer = agent.run("inspect workspace")
    assert agent.last_task_status == "incomplete"
    assert "maximum task time" in answer
    assert "Done —" in answer
    assert "Not done —" in answer
    assert len(calls) == 1


def test_six_consecutive_non_success_steps_stops_incomplete(tmp_path, monkeypatch):
    reg = ToolRegistry()
    reg.register("always_fail", "Fails", lambda n=0: (_ for _ in ()).throw(RuntimeError("boom")))
    calls = []

    class FailingLLM:
        def chat(self, messages, **kwargs):
            calls.append(messages)
            return json.dumps({"action": "always_fail", "arguments": {"n": len(calls)}})

    agent = _make_agent(tmp_path, monkeypatch, FailingLLM(), registry=reg, max_steps=12, max_task_seconds=60)
    answer = agent.run("do something")
    assert agent.last_task_status == "incomplete"
    assert "6 consecutive steps" in answer
    assert len(calls) == 6
    # Identical consecutive errors collapsed into "same error xN"
    assert "same error x5" in calls[-1][-1]["content"]


def test_history_compaction_truncation_and_finish_rejection(tmp_path, monkeypatch):
    reg = ToolRegistry()
    reg.register("read_file", "Read", lambda relative_path: "A" * 1000)
    reg.register("list_files", "List", lambda relative_path=".": ["a.py"])
    reg.register("safe_write_file", "Write", lambda relative_path, content: "written")
    seen_messages = []
    step_idx = 0

    class ScriptedLLM:
        def chat(self, messages, **kwargs):
            nonlocal step_idx
            step_idx += 1
            seen_messages.append([dict(m) for m in messages])
            if step_idx <= 5:
                return json.dumps({"action": "read_file", "arguments": {"relative_path": f"a{step_idx}.py"}})
            if step_idx == 6:
                return json.dumps({"action": "finish", "answer": "done"})
            return json.dumps({"action": "safe_write_file", "arguments": {"relative_path": "a.py", "content": "x"}})

    agent = _make_agent(tmp_path, monkeypatch, ScriptedLLM(), registry=reg, max_steps=7, max_task_seconds=60)
    agent.run("Fix the bug in a.py")

    # After 5 read_file steps, step 6 sees EARLIER STEPS summary for step 1 + last 4 verbatim
    msg6 = seen_messages[5]
    assert "EARLIER STEPS:\nstep 1: read_file succeeded" in msg6[1]["content"]
    # Tool output truncated to 600 chars
    assert "A" * 601 not in msg6[-1]["content"]
    assert "A" * 500 in msg6[-1]["content"]

    # After rejected finish on step 6, step 7 sees compact 1-line rejection
    msg7 = seen_messages[6]
    assert msg7[-1]["content"].startswith("Finish rejected: next required stage:")
    assert "COMPLETION BLOCKED" not in msg7[-1]["content"]


def test_coding_task_scopes_tools_to_coding_allowlist(tmp_path, monkeypatch):
    reg = ToolRegistry()
    for name in ("list_files", "read_file", "safe_write_file", "run_pytest", "web_search", "capture_screen"):
        reg.register(name, f"Tool {name}", lambda **kw: "ok")

    class DummyLLM:
        def chat(self, **kw):
            return json.dumps({"action": "finish", "answer": "ok"})

    agent = _make_agent(tmp_path, monkeypatch, DummyLLM(), registry=reg)
    coding_names = {t["name"] for t in agent._available_tool_specs("Fix the bug in calculator.py")}
    assert coding_names == {"list_files", "read_file", "safe_write_file", "run_pytest"}

    non_coding_names = {t["name"] for t in agent._available_tool_specs("search the web for python news")}
    assert "web_search" in non_coding_names


def test_registry_execute_drops_empty_optional_args_but_keeps_bool_defaults():
    reg = ToolRegistry()
    reg.register(
        "sample",
        "Sample tool",
        lambda req, opt="fallback", flag=False: (req, opt, flag),
    )
    assert reg.execute("sample", {"req": "ok", "opt": False, "flag": False}) == ("ok", "fallback", False)
    assert reg.execute("sample", {"req": "ok", "opt": None}) == ("ok", "fallback", False)
    assert reg.execute("sample", {"req": "ok", "opt": ""}) == ("ok", "fallback", False)


def test_router_fallback_handles_conversational_questions_without_question_mark():
    from core.router import AraniRouter

    class GarbageLLM:
        def generate(self, **kw):
            return "not json at all"

    router = AraniRouter(llm=GarbageLLM())
    assert router.classify("edo you know any commands about cls")["intent"] == "QUESTION"
    assert router.classify("cls is a command from linux, can you tell which linux versions use this")["intent"] == "QUESTION"
