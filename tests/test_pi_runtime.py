"""Tests for PiAgentRuntime (`core/pi_runtime.py`) and gateway wiring."""

from __future__ import annotations

import json
from pathlib import Path

from core.gateway import AraniGatewayHub
from core.pi_runtime import PiAgentRuntime
from tools.registry import ToolRegistry


def test_step_limit_respects_config_and_explicit_override():
    config = {"agent": {"max_steps": 15}}
    assert PiAgentRuntime(registry=object(), config=config).max_steps == 15
    assert PiAgentRuntime(registry=object(), config=config, max_steps=3).max_steps == 3
    assert PiAgentRuntime(registry=object()).max_steps == 12


def test_pi_runtime_executes_tool_loop_and_returns_final_answer(tmp_path):
    reg = ToolRegistry()
    reg.register(
        name="read_note",
        description="Read a note",
        function=lambda name: f"content-of-{name}",
    )
    reg.register(
        name="run_shell",
        description="Run shell",
        function=lambda cmd: "should-not-run",
    )

    class _FakeLLM:
        def __init__(self):
            self.calls = []

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.2):
            self.calls.append({"messages": list(messages), "tools": [t["name"] for t in (tools or [])]})
            if len(self.calls) == 1:
                return json.dumps({"action": "read_note", "arguments": {"name": "todo.md"}})
            return "Read todo.md: content-of-todo.md"

    events = []
    rt = PiAgentRuntime(
        llm=_FakeLLM(),
        arani_root=tmp_path,
        registry=reg,
        progress_callback=events.append,
    )
    res = rt.run("Read todo.md", context={"restricted_mode": True})

    assert res["status"] == "completed"
    assert res["steps"] == 2
    assert "content-of-todo.md" in res["answer"]
    # Restricted mode filtered out run_shell from tool schemas
    assert "run_shell" not in rt.llm.calls[0]["tools"]
    assert "read_note" in rt.llm.calls[0]["tools"]
    assert any(e["type"] == "tool_executed" and e["tool"] == "read_note" for e in events)


def test_gateway_uses_pi_runtime_when_configured(tmp_path):
    class _FakeLLM:
        model_id = "dummy-local"
        last_model_used = "dummy-local"

        def generate(self, **kw):
            return '{"lane":"task","when":"","task":"","query":""}'

        def chat(self, **kw):
            return "Pi runtime completed the task."

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={
            "agent": {"runtime": "pi"},
            "model": {"chat_model": "dummy", "task_model": "dummy", "name": "dummy"},
            "security": {"allow_workspace_only": True},
        },
        llm_factory=lambda **kw: _FakeLLM(),
    )
    res = hub.handle_request("Create helper.py in workspace", mode="agent")
    assert res["status"] == "completed"
    assert res["result"]["agent"] == "PiAgentRuntime"
    assert "Pi runtime completed" in res["answer"]


def test_pi_runtime_streams_answer_tokens_and_suppresses_tool_call_tokens(tmp_path):
    reg = ToolRegistry()
    reg.register(name="read_note", description="Read a note", function=lambda name: f"note:{name}")

    class _StreamingLLM:
        def __init__(self):
            self.step = 0

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0, stream_callback=None):
            self.step += 1
            if self.step == 1:
                chunks = ["<tool_call>", "<function=read_note>", '<parameter=name>a.md</parameter></function></tool_call>']
                for c in chunks:
                    stream_callback(c)
                return "".join(chunks)
            for c in ("Hello ", "world!"):
                stream_callback(c)
            return "Hello world!"

    events = []
    rt = PiAgentRuntime(llm=_StreamingLLM(), arani_root=tmp_path, registry=reg, progress_callback=events.append)
    res = rt.run("Read a.md")

    assert res["status"] == "completed"
    token_events = [e for e in events if e["type"] == "token_delta"]
    assert all(e["step"] == 2 for e in token_events)
    assert "".join(e["delta"] for e in token_events) == "Hello world!"


def test_arani_llm_streams_content_and_tool_calls_with_tools_enabled():
    from types import SimpleNamespace
    from core.llm import AraniLLM

    llm = AraniLLM.__new__(AraniLLM)
    llm.model_id = "test-model"
    llm.base_url = "http://127.0.0.1:1234/v1"
    llm.temperature = 0.0
    llm.max_tokens = 256
    llm._openai_tool_schemas = lambda tools: [{"type": "function", "function": {"name": t["name"]}} for t in (tools or [])]

    # Case A: text content streamed even when tools are passed
    llm._create_completion_with_autoload = lambda kw: [
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Hi ", tool_calls=None))]),
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="there", tool_calls=None))]),
    ]
    seen: list[str] = []
    out = llm._chat_impl_openai(
        messages=[{"role": "user", "content": "hi"}],
        tools=[{"name": "read_note"}],
        stream_callback=seen.append,
    )
    assert out == "Hi there"
    assert seen == ["Hi ", "there"]

    # Case B: native streamed tool_calls accumulated into JSON action without leaking to stream_callback
    llm._create_completion_with_autoload = lambda kw: [
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
            content=None,
            tool_calls=[SimpleNamespace(function=SimpleNamespace(name="read_note", arguments='{"name":'))],
        ))]),
        SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(
            content=None,
            tool_calls=[SimpleNamespace(function=SimpleNamespace(name=None, arguments='"a.md"}'))],
        ))]),
    ]
    seen.clear()
    out_tc = llm._chat_impl_openai(
        messages=[{"role": "user", "content": "read"}],
        tools=[{"name": "read_note"}],
        stream_callback=seen.append,
    )
    assert json.loads(out_tc) == {"action": "read_note", "arguments": {"name": "a.md"}}
    assert seen == []


def test_pi_runtime_flushes_compacted_messages_to_memory(tmp_path):
    from memory.manager import MemoryManager

    reg = ToolRegistry()
    reg.register(name="read_note", description="Read a note", function=lambda name: f"note-content-{name}")

    class _MultiStepLLM:
        def __init__(self):
            self.calls = 0

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            self.calls += 1
            if self.calls <= 4:
                return json.dumps({"action": "read_note", "arguments": {"name": f"f{self.calls}.md"}})
            return "All notes read."

    mm = MemoryManager(db_path=tmp_path / "memory" / "arani_memory.db")
    events = []
    rt = PiAgentRuntime(
        llm=_MultiStepLLM(),
        arani_root=tmp_path,
        registry=reg,
        progress_callback=events.append,
        memory_manager=mm,
    )
    res = rt.run("Read four important project notes in sequence")
    assert res["status"] == "completed"
    assert any(e["type"] == "memory_flushed" for e in events)
    saved = mm.store.list_memories(category="compaction_flush", limit=20)
    assert len(saved) >= 1
    assert (tmp_path / "memory" / "MEMORY.md").is_file()


def test_pi_runtime_model_tier_scaling_preserves_small_and_expands_large(tmp_path):
    from core.pi_runtime import is_large_model

    class _SmallLLM:
        model_id = "qwen2.5-coder-3b-instruct-generic-gpu:2"

        def is_local_endpoint(self):
            return True

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            self.seen_tools = [t["name"] for t in (tools or [])]
            return "Done."

    class _LargeLLM:
        model_id = "claude-3-7-sonnet"

        def is_local_endpoint(self):
            return False

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            self.seen_tools = [t["name"] for t in (tools or [])]
            return "Done."

    assert is_large_model(_SmallLLM(), {}) is False
    assert is_large_model(_LargeLLM(), {}) is True

    reg = ToolRegistry()
    for name in ("list_files", "read_file", "largest_file", "csv_summary", "patch_file"):
        reg.register(name=name, description=name, function=lambda **kw: "ok")

    small = _SmallLLM()
    PiAgentRuntime(llm=small, arani_root=tmp_path, registry=reg).run("Find the largest file in workspace")
    assert "largest_file" in small.seen_tools
    assert "csv_summary" not in small.seen_tools  # small model keeps narrow intent tools

    large = _LargeLLM()
    PiAgentRuntime(llm=large, arani_root=tmp_path, registry=reg).run("Find the largest file in workspace")
    assert {"largest_file", "csv_summary", "patch_file"}.issubset(set(large.seen_tools))


def test_api_doctor_endpoint_returns_readiness():
    from fastapi.testclient import TestClient
    from api.app import app

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        resp = client.get("/api/v1/doctor")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "models" in body and "sandbox" in body and "channels" in body and "memory" in body


def test_pi_runtime_uses_experience_guidance_and_gateway_distills_skill(tmp_path):
    seen_prompts = []

    class _GuidanceLLM:
        model_id = "qwen2.5-coder-3b-instruct-generic-gpu:2"

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            seen_prompts.append(system_prompt)
            return "Done."

    reg = ToolRegistry()
    rt = PiAgentRuntime(llm=_GuidanceLLM(), arani_root=tmp_path, registry=reg)
    rt.run("Explain architecture", context={"experience_guidance": "Always cite verified files."})
    assert "Always cite verified files." in seen_prompts[0]

    # Gateway skill distillation on >= 3 successful tool calls
    class _FakeOrch:
        def run(self, text, context=None, thread_id=None):
            return {
                "status": "completed",
                "answer": "All done",
                "tool_calls": [
                    {"step": 1, "tool": "list_files", "status": "success"},
                    {"step": 2, "tool": "read_file", "status": "success"},
                    {"step": 3, "tool": "write_file", "status": "success"},
                ],
            }

    events = []
    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={
            "model": {"chat_model": "dummy", "task_model": "dummy", "name": "dummy"},
            "security": {"allow_workspace_only": True},
            "harness_learning": {"auto_distill_skills": True},
        },
        llm_factory=lambda **kw: _GuidanceLLM(),
        orchestrator_factory=lambda: _FakeOrch(),
    )
    res = hub.handle_request("Inspect and update report", mode="agent", event_callback=events.append)
    assert res["status"] == "completed"
    distilled = [e for e in events if e.get("type") == "skill_distilled"]
    assert len(distilled) == 1
    assert (tmp_path / "skills" / "learned" / distilled[0]["name"] / "SKILL.md").is_file()


def test_pi_runtime_blocks_duplicate_mutation_and_injects_sandbox_session(tmp_path):
    exec_calls = []
    reg = ToolRegistry()
    reg.register(name="write_file", description="Write", function=lambda path, content: "wrote")
    reg.register(
        name="execute_sandboxed_command",
        description="Run in sandbox",
        function=lambda command, session_id=None: exec_calls.append((command, session_id)) or "ok",
    )

    class _DupAndSbxLLM:
        def __init__(self):
            self.step = 0

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            self.step += 1
            if self.step in (1, 2):
                return json.dumps({"action": "write_file", "arguments": {"path": "a.txt", "content": "hi"}})
            if self.step == 3:
                return json.dumps({"action": "execute_sandboxed_command", "arguments": {"command": "ls"}})
            return "Finished."

    rt = PiAgentRuntime(llm=_DupAndSbxLLM(), arani_root=tmp_path, registry=reg)
    res = rt.run(
        "Run sandbox check",
        context={"sandbox_policy": {"docker_isolated": True, "session_key": "telegram:1001"}},
    )
    assert res["status"] == "completed"
    assert res["tool_calls"][0]["status"] == "success"
    assert res["tool_calls"][1]["status"] == "duplicate_blocked"
    assert exec_calls == [("ls", "telegram:1001")]


def test_inline_design_is_not_executed_as_a_tool(tmp_path):
    registry = ToolRegistry()
    executed = []
    registry.register(name="create_todo", description="Create", function=lambda: executed.append(True))

    class Designer:
        def chat(self, *, tools, **kwargs):
            assert tools is None
            return '{"name": "create_todo", "parameters": {}}'

    runtime = PiAgentRuntime(llm=Designer(), arani_root=tmp_path, registry=registry)
    result = runtime.run("Design a REST API for TODO items")
    assert result["status"] == "completed"
    assert "create_todo" in result["answer"]
    assert not executed


def test_local_review_excludes_search_tools(tmp_path):
    registry = ToolRegistry()
    for name in ("read_file", "search_codebase", "web_search", "fetch_webpage", "search_news",
                 "research_topic", "research_topic_ai"):
        registry.register(name=name, description=name, function=lambda: None)

    class Reviewer:
        model_id = "qwen-3b"

        def chat(self, *, tools, **kwargs):
            self.offered = {tool["name"] for tool in tools}
            return "Ready to review."

    llm = Reviewer()
    runtime = PiAgentRuntime(llm=llm, arani_root=tmp_path, registry=registry)
    runtime.run("Don't search the web, just review the latest changes in my repo")
    assert llm.offered == {"read_file", "search_codebase"}


def test_small_model_research_filters_irrelevant_tools(tmp_path):
    registry = ToolRegistry()
    for name in ("web_search", "manage_scheduled_task", "write_file"):
        registry.register(name=name, description=name, function=lambda: None)

    class Researcher:
        model_id = "qwen-3b"

        def chat(self, *, tools, **kwargs):
            assert [tool["name"] for tool in tools] == ["web_search"]
            return "Done."

    runtime = PiAgentRuntime(llm=Researcher(), arani_root=tmp_path, registry=registry)
    runtime.run("Research cloud pricing")


def test_failed_tools_cannot_be_reported_as_completed(tmp_path):
    reg = ToolRegistry()

    def fail():
        raise ValueError("invalid schedule")

    reg.register(name="manage_scheduled_task", description="Schedule", function=fail)
    replies = iter(['{"action":"manage_scheduled_task","arguments":{}}', "Created successfully."])

    class Scheduler:
        def chat(self, *, system_prompt, **kwargs):
            from datetime import datetime
            local_now = system_prompt.split("Local time now: ")[1].split(". Set")[0]
            assert datetime.fromisoformat(local_now).utcoffset() is not None
            return next(replies)

    result = PiAgentRuntime(llm=Scheduler(), arani_root=tmp_path, registry=reg).run("Create a scheduled task")
    assert result["status"] == "incomplete"


def test_numeric_tool_argument_variant():
    parsed = PiAgentRuntime._parse_tool_call(
        "<tool_call><function=linear_trend><parameter=values=[1,2,3]</parameter>"
        "<parameter=periods=2></parameter></tool_call>"
    )
    assert parsed == ("linear_trend", {"values": "[1,2,3]", "periods": "2"})


def test_repeated_statistics_use_verified_result_once(tmp_path):
    reg = ToolRegistry()
    calls = []

    def describe(values):
        calls.append(values)
        return {"mean": 3}

    reg.register(name="describe_numbers", description="Summary", function=describe)

    class Repeater:
        def chat(self, *, tools, messages, **kwargs):
            if tools:
                return '{"action":"describe_numbers","arguments":{"values":[2,4]}}'
            assert '"mean": 3' in messages[-1]["content"]
            return "Mean: 3"

    runtime = PiAgentRuntime(llm=Repeater(), arani_root=tmp_path, registry=reg)
    result = runtime.run("Show statistics for [2,4]")
    assert result["answer"] == "Mean: 3"
    assert calls == [[2, 4]]


def test_explicit_test_request_requires_execution(tmp_path):
    reg = ToolRegistry()
    reg.register(name="run_pytest", description="Test", function=lambda: "PYTEST STATUS: PASSED")

    class Explainer:
        def chat(self, **kwargs):
            return "Expected output is 42."

    runtime = PiAgentRuntime(llm=Explainer(), arani_root=tmp_path, registry=reg)
    result = runtime.run("Fix Python code, then test the result")
    assert result["status"] == "incomplete"
    assert result["steps"] == 2
    assert runtime.run("Fix Python code and test the result")["status"] == "incomplete"
    assert runtime.run("Explain Python code, do not run tests")["steps"] == 1


def test_pytest_requires_a_passing_result_and_can_retry_after_writes(tmp_path):
    reg = ToolRegistry()
    outcomes = iter(["PYTEST STATUS: FAILED", "PYTEST STATUS: PASSED"])
    reg.register(name="run_pytest", description="Run", function=lambda: next(outcomes))
    reg.register(name="write_file", description="Write", function=lambda: "wrote")
    actions = iter(["run_pytest", "run_pytest", "write_file", "run_pytest", None])

    class ScriptedLLM:
        def chat(self, **kwargs):
            action = next(actions)
            return json.dumps({"action": action, "arguments": {}}) if action else "Done."

    result = PiAgentRuntime(llm=ScriptedLLM(), arani_root=tmp_path, registry=reg).run("Fix Python tests")
    assert [call["status"] for call in result["tool_calls"]] == [
        "failed", "repeat_blocked", "success", "success",
    ]


def test_failed_read_can_retry_after_write(tmp_path):
    reg = ToolRegistry()
    path = tmp_path / "module.py"
    reg.register(name="read_file", description="Read", function=lambda: path.read_text())
    reg.register(name="write_file", description="Write", function=lambda: path.write_text("x = 1"))
    actions = iter(["read_file", "read_file", "write_file", "read_file", "write_file", None])

    class ScriptedLLM:
        def chat(self, **kwargs):
            action = next(actions)
            return json.dumps({"action": action, "arguments": {}}) if action else "Done."

    runtime = PiAgentRuntime(llm=ScriptedLLM(), arani_root=tmp_path, registry=reg)
    result = runtime.run("Write and inspect a Python module")
    assert [call["status"] for call in result["tool_calls"]] == [
        "failed", "repeat_blocked", "success", "success", "duplicate_blocked",
    ]


def test_pi_runtime_code_lane_narrows_tools_and_gateway_accepts_incomplete(tmp_path):
    class _CodeSmallLLM:
        model_id = "qwen2.5-coder-3b-instruct-generic-gpu:2"

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            self.seen_tools = [t["name"] for t in (tools or [])]
            return "def fib(n): return n"

    reg = ToolRegistry()
    for name in ("write_file", "execute_workspace_python", "run_pytest", "desktop_click", "ocr_image"):
        reg.register(name=name, description=name, function=lambda **kw: "ok")

    llm = _CodeSmallLLM()
    PiAgentRuntime(llm=llm, arani_root=tmp_path, registry=reg).run("Write a Python function fibonacci(n)")
    assert {"write_file", "execute_workspace_python", "run_pytest"}.issubset(set(llm.seen_tools))
    assert "desktop_click" not in llm.seen_tools
    assert "ocr_image" not in llm.seen_tools

    class _IncompleteOrch:
        def run(self, text, context=None, thread_id=None):
            return {"status": "incomplete", "answer": "Timed out"}

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={"model": {"chat_model": "dummy", "task_model": "dummy", "name": "dummy"}, "security": {"allow_workspace_only": True}},
        llm_factory=lambda **kw: llm,
        orchestrator_factory=lambda: _IncompleteOrch(),
    )
    res = hub.handle_request("Refactor code", mode="agent")
    assert res["status"] == "incomplete"


def test_recall_routing_and_pi_runtime_profile_injection(tmp_path):
    from core.frontdoor import handle_message
    from core.router import AraniRouter
    from memory.arani_profile import AraniProfileStore

    # 1. Contraction recall phrasing routes to QUESTION (never CLARIFY).
    router = AraniRouter()
    r = router.classify("Don't you remember my skills")
    assert r["intent"] == "QUESTION"

    # 2. Mid-file MEMORY.md section surfaces for both skills and prospect-list queries.
    mem_dir = tmp_path / "memory"
    store = AraniProfileStore(mem_dir)
    store.write(
        "user",
        "# User\n\n## Identity\n- Name: Demo\n- Location: Hyderabad\n\n"
        "## Professional Background\n- Experienced in Python and FastAPI.\n",
    )
    store.write(
        "memory",
        "# Memory\n\n## M001 — Overview\n- General project note.\n" + ("- Padding line.\n" * 40)
        + "\n## M004 — Services\n- Business focus: WordPress and FastAPI\n"
        "- Personal Portfolio: https://example.dev/\n\n## M009 — Unrelated\n- Random trailing note.\n",
    )
    skills_ctx = store.context_snippet(max_chars=2000, query="Don't you remember my skills")
    assert "Python and FastAPI" in skills_ctx
    assert "https://example.dev/" in skills_ctx

    clients_ctx = store.context_snippet(max_chars=2000, query="build a prospect list for my freelance services")
    assert "WordPress and FastAPI" in clients_ctx
    assert "https://example.dev/" in clients_ctx

    # 3. PiAgentRuntime injects profile context and exposes manage_memory for prospect tasks.
    seen_prompts = []

    class _LLM:
        def is_local_endpoint(self):
            return False

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            seen_prompts.append(system_prompt)
            return "Used saved profile."

    reg = ToolRegistry()
    reg.register(name="manage_memory", description="Recall memory", function=lambda operation="recall", query="": "ok")
    reg.register(name="web_search", description="Search web", function=lambda query: "ok")
    rt = PiAgentRuntime(llm=_LLM(), arani_root=tmp_path, registry=reg)
    res = rt.run("build a prospect list and outreach playbook for my freelance services")
    assert res["status"] == "completed"
    assert "WordPress and FastAPI" in seen_prompts[0]
    assert "https://example.dev/" in seen_prompts[0]
    assert "BEFORE asking" in seen_prompts[0]

    # 4. Frontdoor coerces personal CLARIFY into QUESTION and gateway clarify never says "Explicit chat mode."
    class _ClarifyRouter(AraniRouter):
        def classify(self, text):
            return {"intent": "CLARIFY", "reason": "mock clarify"}

    class _Hub:
        config = {}
        arani_root = tmp_path
        intent_router = _ClarifyRouter()

        def handle_request(self, text, mode="auto", **kw):
            return {"intent": mode.upper(), "status": "completed", "answer": f"mode={mode}"}

    out = handle_message(
        "Don't you remember my skills",
        channel="cli",
        user="tester",
        hub=_Hub(),
        chat_handler=lambda **kw: "ok",
    )
    assert out["intent"] == "QUESTION"

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={"model": {"chat_model": "dummy", "task_model": "dummy", "name": "dummy"}},
        llm_factory=lambda **kw: _LLM(),
    )
    clar = hub.handle_request("hmm", mode="clarify")
    assert "Explicit chat mode" not in clar["answer"]


def test_notion_search_tool_registration_and_mocked_response(tmp_path, monkeypatch):
    import io
    import urllib.request
    from tools.arani_tools import build_registry

    reg_off = build_registry(workspace_root=str(tmp_path), config={"security": {"allow_network": False}})
    assert "notion_search" in {t["name"] for t in reg_off.list_tools()}
    assert reg_off.execute("notion_search", {"query": "ExampleCo"})["ok"] is False

    monkeypatch.delenv("NOTION_API_KEY", raising=False)
    reg_on = build_registry(workspace_root=str(tmp_path), config={"security": {"allow_network": True}})
    assert "NOTION_API_KEY" in reg_on.execute("notion_search", {"query": "ExampleCo"})["error"]

    monkeypatch.setenv("NOTION_API_KEY", "ntn_test_token")
    payload = {
        "results": [
            {"id": "db-1", "object": "database", "title": [{"plain_text": "ExampleCo Leads"}], "url": "https://notion.so/db1", "last_edited_time": "2026-12-19"},
            {"id": "pg-1", "object": "page", "properties": {"Name": {"type": "title", "title": [{"plain_text": "Pitch Notes"}]}}, "url": "https://notion.so/pg1", "last_edited_time": "2026-12-19"},
        ]
    }

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=15: _FakeResp(json.dumps(payload).encode("utf-8")))
    res = reg_on.execute("notion_search", {"query": "ExampleCo"})
    assert res["ok"] is True and res["count"] == 2
    assert [r["title"] for r in res["results"]] == ["ExampleCo Leads", "Pitch Notes"]
