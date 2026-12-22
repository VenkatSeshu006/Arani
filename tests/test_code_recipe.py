"""Tests for the greenfield code recipe in core/code_recipe.py and core/agent.py."""

from __future__ import annotations

import core.agent as agent_mod
from core.agent import AraniAgent
from tools.filesystem import AraniFilesystem
from tools.registry import ToolRegistry


def _make_recipe_agent(tmp_path, monkeypatch, llm, *, pytest_outcomes):
    fs = AraniFilesystem(str(tmp_path / "ws"))
    reg = ToolRegistry()
    reg.register("safe_write_file", "Write file", lambda relative_path, content: fs.write_file(relative_path, content))
    outcome_iter = iter(pytest_outcomes)
    reg.register("run_pytest", "Run pytest", lambda relative_path=".", test_path=None: next(outcome_iter))
    monkeypatch.setattr(agent_mod, "AraniLLM", lambda *a, **kw: llm)
    monkeypatch.setattr(agent_mod, "build_registry", lambda *a, **kw: reg)
    agent = AraniAgent(max_steps=6)
    agent.llm = llm
    agent.registry = reg
    agent.workspace_root = str(fs.workspace_root)
    return agent, fs


def test_greenfield_recipe_valid_reply_writes_files_and_runs_pytest(tmp_path, monkeypatch):
    calls = []

    class FakeLLM:
        def chat(self, messages, tools=None, **kw):
            calls.append((messages, tools))
            return (
                "```python\ndef fibonacci(n: int) -> int:\n"
                "    a, b = 0, 1\n    for _ in range(n):\n        a, b = b, a + b\n    return a\n```\n"
                "```python\ndef test_fib():\n    assert fibonacci(10) == 55\n```"
            )

    agent, fs = _make_recipe_agent(
        tmp_path,
        monkeypatch,
        FakeLLM(),
        pytest_outcomes=["PYTEST STATUS: PASSED\n1 passed"],
    )
    ans = agent.run("Write a Python function fibonacci(n) that returns the nth Fibonacci number.")
    assert agent.last_task_status == "completed"
    assert len(calls) == 1
    assert calls[0][1] is None
    assert "fibonacci.py" in ans
    assert "test_fibonacci.py" in ans
    # Prepend import when missing
    folders = list(fs.workspace_root.iterdir())
    assert len(folders) == 1
    assert len(folders[0].name) <= 40
    test_text = (folders[0] / "test_fibonacci.py").read_text(encoding="utf-8")
    assert test_text.startswith("from fibonacci import *")


def test_greenfield_recipe_malformed_twice_falls_back_to_agent_loop(tmp_path, monkeypatch):
    calls = []

    class BadThenLoopLLM:
        def chat(self, messages, tools=None, **kw):
            calls.append(messages[-1]["content"])
            if len(calls) <= 2:
                return "no fenced blocks here"
            return '{"action": "finish", "answer": "fallback finished"}'

    agent, _ = _make_recipe_agent(tmp_path, monkeypatch, BadThenLoopLLM(), pytest_outcomes=[])
    agent.run("Create a Python script that prints hello")
    # 2 recipe attempts + fallback agent loop calls
    assert len(calls) >= 3
    assert calls[1] == "Reply with exactly two ```python blocks."


def test_greenfield_recipe_failing_tests_triggers_exactly_one_repair_call(tmp_path, monkeypatch):
    calls = []

    class RepairLLM:
        def chat(self, messages, tools=None, **kw):
            calls.append(messages[-1]["content"])
            if len(calls) == 1:
                return (
                    "```python\ndef add_one(x):\n    return x\n```\n"
                    "```python\nfrom add_one import add_one\ndef test_add():\n    assert add_one(1) == 2\n```"
                )
            return (
                "```python\ndef add_one(x):\n    return x + 1\n```\n"
                "```python\nfrom add_one import add_one\ndef test_add():\n    assert add_one(1) == 2\n```"
            )

    agent, _ = _make_recipe_agent(
        tmp_path,
        monkeypatch,
        RepairLLM(),
        pytest_outcomes=[
            "PYTEST STATUS: FAILED\n1 failed",
            "PYTEST STATUS: PASSED\n1 passed",
        ],
    )
    ans = agent.run("Write a Python function add_one that adds 1")
    assert agent.last_task_status == "completed"
    assert len(calls) == 2
    assert "Pytest output:" in calls[1]
    assert "1 passed" in ans


def test_greenfield_recipe_splits_single_combined_python_block(tmp_path, monkeypatch):
    class CombinedBlockLLM:
        def chat(self, messages, tools=None, **kw):
            return (
                "```python\ndef fibonacci(n):\n    return 55 if n == 10 else n\n\n"
                "# Test file: test_fibonacci.py\nimport pytest\n\n"
                "def test_fibonacci():\n    assert fibonacci(10) == 55\n```\n"
                "```bash\npytest test_fibonacci.py\n```"
            )

    agent, fs = _make_recipe_agent(
        tmp_path,
        monkeypatch,
        CombinedBlockLLM(),
        pytest_outcomes=["PYTEST STATUS: PASSED\n1 passed"],
    )
    ans = agent.run("Write a Python function fibonacci(n) that returns the nth Fibonacci number.")
    assert agent.last_task_status == "completed"
    assert "1 passed" in ans
    folders = list(fs.workspace_root.iterdir())
    assert (folders[0] / "fibonacci.py").is_file()
    test_text = (folders[0] / "test_fibonacci.py").read_text(encoding="utf-8")
    assert "from fibonacci import *" in test_text
