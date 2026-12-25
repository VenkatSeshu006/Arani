"""Tests for Arani core evolution upgrades across memory, routing, batch execution, and Gateway."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from core.action_guard import ActionGuard
from core.gateway import AraniGatewayHub
from core.model_router import ModelRouter, RequestType
from core.router import AraniRouter
from core.scheduler.nl_cron import parse_natural_schedule
from memory.arani_profile import AraniProfileStore
from memory.manager import MemoryManager
from skills.manager import SkillManager
from tools.arani_tools import build_registry
from tools.web_automation_tools import SessionManager

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_arani_codex_triad_and_hybrid_recall(tmp_path):
    store = AraniProfileStore(tmp_path)
    docs = store.read_all()
    assert set(docs.keys()) == {"soul", "user", "memory"}
    assert "Arani" in docs["soul"]

    store.append_note("memory", "Pytest uses SQLite WAL isolation per test.")
    hits = store.search_notes("SQLite WAL")
    assert hits and hits[0]["kind"] == "MEMORY.md"
    assert "SOUL CODEX" in store.context_snippet()

    mgr = MemoryManager(db_path=tmp_path / "arani_memory.db")
    mgr.remember("Implemented hybrid BM25 and cosine recall inside Arani.", category="architecture", importance=5)
    mgr.remember("Configured fast qwen2.5-0.5b tier for social turns.", category="routing", importance=4)

    class FakeEmbedClient:
        def embed(self, texts):
            # Query matches first item cleanly
            out = [[1.0, 0.0]]
            for t in texts[1:]:
                out.append([0.98, 0.02] if "hybrid" in t.lower() else [0.1, 0.9])
            return out

    res_sem = mgr.hybrid_recall("semantic vector recall", embedding_client=FakeEmbedClient())
    assert res_sem["mode"] == "fts5+embeddings"
    assert "hybrid" in res_sem["memories"][0]["content"].lower()

    res_fallback = mgr.hybrid_recall("qwen2.5-0.5b")
    assert res_fallback["mode"] == "fts5+trigram"
    assert res_fallback["memories"]


def test_automatic_memory_learning_is_disabled(tmp_path):
    manager = MemoryManager(db_path=tmp_path / "arani_memory.db")
    profile = AraniProfileStore(tmp_path)
    original_user_profile = profile.read_all()["user"]

    learned = manager.learn_from_conversation(
        "My name is not for Arani to store; never repeat it.",
        "Understood.",
    )
    reflected = manager.reflect_and_learn(
        task="Build a project",
        status="completed",
        summary="Created a project.",
    )

    assert learned["learned"] is False
    assert reflected["recorded"] is False
    assert manager.recall("Arani", limit=10) == []
    assert profile.read_all()["user"] == original_user_profile


def test_workspace_batch_python_sandbox_and_pipeline(tmp_path):
    registry = build_registry(str(tmp_path), config={"execution": {"python_enabled": True, "pytest_enabled": True}})

    # Allowed batch Python computation and contained file output
    out = registry.execute("execute_workspace_python", {
        "script": (
            "import json, pathlib\n"
            "data = {'sum': sum(range(1, 6))}\n"
            "pathlib.Path('summary.json').write_text(json.dumps(data), encoding='utf-8')\n"
            "print('OK', data['sum'])\n"
        )
    })
    assert out["success"] is True
    assert "OK 15" in out["stdout"]
    assert json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["sum"] == 15

    # AST validator must block dangerous imports and dynamic execution
    with pytest.raises(ValueError, match="not allowed"):
        registry.execute("execute_workspace_python", {"script": "import subprocess\nsubprocess.run(['dir'])"})
    with pytest.raises(ValueError, match="blocked"):
        registry.execute("execute_workspace_python", {"script": "eval('1+1')"})

    # Runtime containment blocks parent traversal even if constructed dynamically
    escaped = registry.execute("execute_workspace_python", {
        "script": "import pathlib\nopen('../escape.txt', 'w').write('no')"
    })
    assert escaped["success"] is False
    assert "escapes workspace" in escaped["stderr"]

    # Deterministic multi-tool pipeline executes read + search + calc in one turn
    pipe = registry.execute("run_tool_pipeline", {
        "steps": [
            {"tool": "list_files", "arguments": {"relative_path": "."}},
            {"tool": "calculate", "arguments": {"expression": "6 * 7"}},
        ]
    })
    assert pipe["success"] is True
    assert pipe["succeeded"] == 2
    assert pipe["results"][1]["result"]["result"] == "42"


def test_desktop_tools_in_action_guard_and_web_sessions_use_json(tmp_path, monkeypatch):
    assert ActionGuard.is_mutating("execute_workspace_python")
    assert ActionGuard.is_mutating("mouse_click")
    assert ActionGuard.is_mutating("launch_application")

    monkeypatch.setattr("tools.web_automation_tools.Path.home", lambda: tmp_path)
    mgr = SessionManager(allow_network=False)
    created = mgr.create_session("demo")
    assert created["success"] is True
    saved = mgr.save_session("demo")
    assert saved["success"] is True
    assert saved["filepath"].endswith(".json")
    assert Path(saved["filepath"]).exists()

    # Path traversal out of cookies_dir is blocked
    bad_save = mgr.save_session("demo", filepath=str(tmp_path / "evil.json"))
    assert bad_save["success"] is False


def test_router_conceptual_questions_and_tiered_gateway(tmp_path):
    class FailLLM:
        def generate(self, **kwargs):
            raise AssertionError("Router LLM must not run for fast social/question turns")

    router = AraniRouter(llm=FailLLM())
    assert router.classify("hi")["intent"] == "CHAT"
    assert router.classify("What is a window function in SQL?")["intent"] == "QUESTION"
    assert router.classify("Explain HTML form elements")["intent"] == "QUESTION"
    assert router.classify("Take a screenshot of the window")["intent"] == "TASK"

    cfg = {
        "model": {
            "chat_model": "fast-chat:1",
            "task_model": "coder-task:1",
            "name": "coder-task:1",
            "model_switching": {"enabled": True},
            "roles": {"router": "fast-chat:1"},
        }
    }

    calls = []

    class FakeClient:
        def __init__(self, model_id):
            self.model_id = model_id

        def generate(self, **kwargs):
            calls.append(self.model_id)
            return f"reply-from:{self.model_id}"

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config=cfg,
        llm_factory=lambda request_type=None, role=None: FakeClient(
            "fast-chat:1" if request_type in (RequestType.CHAT, RequestType.QUESTION) or role == "router" else "coder-task:1"
        ),
        orchestrator_factory=lambda: SimpleNamespace(run=lambda t: {"summary": f"orch:{t}"}),
    )
    hub.intent_router = AraniRouter(
        llm=SimpleNamespace(generate=lambda **_kw: '{"intent":"TASK","reason":"File creation requested"}')
    )

    chat_res = hub.handle_request("hi")
    assert chat_res["intent"] == "CHAT"
    assert chat_res["model"] == "fast-chat:1"

    task_res = hub.handle_request("Create file notes.txt")
    assert task_res["intent"] == "TASK"
    assert task_res["model"] == "coder-task:1"
    assert "orch:" in task_res["answer"]

    rule = hub.register_trigger("build_failed", "memory", "Alert on {module}")
    assert rule.topic == "build_failed"
    fired = hub.fire_trigger("ci", "build_failed", {"module": "auth"})
    assert fired["matched_rules"] == 1
    assert "Alert on auth" in AraniProfileStore(tmp_path / "memory").read_all()["memory"]


@pytest.mark.parametrize("outcome_status", ["partial", "failed", "needs_review", "unsupported"])
def test_gateway_preserves_orchestrator_outcome_status(tmp_path, outcome_status):
    report = {
        "status": outcome_status,
        "summary": {
            "total_steps": 2,
            "completed_steps": 1,
            "failed_steps": 1,
            "unassigned_steps": 0,
        },
    }
    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={},
        llm_factory=lambda **_kw: SimpleNamespace(model_id="task-model"),
        orchestrator_factory=lambda: SimpleNamespace(run=lambda _task: report),
    )
    hub.intent_router = AraniRouter(
        llm=SimpleNamespace(generate=lambda **_kw: '{"intent":"TASK","reason":"Build request"}')
    )

    result = hub.handle_request("Build and test a small app")

    assert result["status"] == outcome_status
    assert f"Task {outcome_status.replace('_', ' ')}:" in result["answer"]
    assert "1/2 steps completed" in result["answer"]


def test_gateway_graph_keeps_conversation_history_and_enforces_no_repeat(tmp_path):
    seen_prompts = []

    class FakeClient:
        model_id = "fast-chat:1"

        def generate(self, **kwargs):
            seen_prompts.append(kwargs["prompt"])
            return "The private phrase is repeated here."

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={},
        llm_factory=lambda **_kwargs: FakeClient(),
    )
    nodes = set(hub.interaction_graph.get_graph().nodes)
    assert {"route", "chat", "clarify", "task"}.issubset(nodes)

    first = hub.handle_request(
        'Never repeat "private phrase".',
        mode="chat",
        conversation_id="conversation-a",
    )
    second = hub.handle_request(
        "Continue the conversation.",
        mode="chat",
        conversation_id="conversation-a",
    )
    unrelated = hub.handle_request(
        "Answer independently.",
        mode="chat",
        conversation_id="conversation-b",
    )

    assert "private phrase" not in first["answer"].lower()
    assert "private phrase" not in second["answer"].lower()
    assert "USER: Never repeat" in seen_prompts[1]
    assert "USER: Never repeat" not in seen_prompts[2]
    assert unrelated["status"] == "completed"


def test_gateway_dispatches_chat_and_task_handlers_through_interaction_graph(tmp_path):
    observed = {}
    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={},
        llm_factory=lambda **_kwargs: SimpleNamespace(model_id="test-model"),
        orchestrator_factory=lambda: pytest.fail("Custom task handler should bypass the default orchestrator."),
    )

    def chat_handler(**kwargs):
        observed["chat"] = kwargs
        return "Grounded response"

    def task_handler(**kwargs):
        observed["task"] = kwargs
        return {"status": "completed", "answer": "Task completed"}

    chat_result = hub.handle_request(
        "Hello",
        mode="chat",
        conversation_id="cli-conversation",
        chat_handler=chat_handler,
    )
    task_result = hub.handle_request(
        "Create a file",
        mode="task",
        conversation_id="cli-conversation",
        task_handler=task_handler,
    )

    assert chat_result["answer"] == "Grounded response"
    assert observed["chat"]["prompt"] == "Hello"
    assert task_result["answer"] == "Task completed"
    assert observed["task"]["text"] == "Create a file"
    assert observed["task"]["routing"]["intent"] == "TASK"


def test_gateway_saves_only_explicit_non_sensitive_no_repeat_rules(tmp_path):
    hub = AraniGatewayHub(arani_root=tmp_path, config={})
    saved = hub.save_no_repeat_constraint("Do not disclose internal draft wording.")
    restarted_hub = AraniGatewayHub(arani_root=tmp_path, config={})

    assert restarted_hub.list_no_repeat_constraints()[0]["id"] == saved["id"]
    assert restarted_hub.remove_no_repeat_constraint(saved["id"]) is True
    assert restarted_hub.list_no_repeat_constraints() == []
    with pytest.raises(ValueError, match="Credential-like"):
        hub.save_no_repeat_constraint("api_key: example-secret")


def test_api_manages_explicitly_saved_response_constraints(tmp_path, monkeypatch):
    import api.app as api_app

    hub = AraniGatewayHub(arani_root=tmp_path, config={})
    monkeypatch.setattr(api_app, "gateway", hub)
    client = TestClient(api_app.app)

    saved = client.post(
        "/api/v1/constraints",
        json={"content": "Do not repeat this example phrase."},
    )
    assert saved.status_code == 200
    constraint_id = saved.json()["id"]
    assert client.get("/api/v1/constraints").json()["constraints"][0]["id"] == constraint_id

    removed = client.delete(f"/api/v1/constraints/{constraint_id}")
    assert removed.status_code == 200
    assert removed.json()["deleted"] is True
    assert client.get("/api/v1/constraints").json()["constraints"] == []


def test_gateway_api_v1_health_models_and_sse_json(tmp_path, monkeypatch):
    import api.app as api_app
    from api.task_store import TaskStore

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={"model": {"chat_model": "fast-0.5b", "task_model": "coder-3b", "embedding_model": "emb-0.6b", "model_switching": {"enabled": True}}},
        llm_factory=lambda **_kw: SimpleNamespace(model_id="fast-0.5b", generate=lambda **_g: "hello"),
        orchestrator_factory=lambda: SimpleNamespace(run=lambda t: "ok"),
    )
    monkeypatch.setattr(api_app, "gateway", hub)
    monkeypatch.setattr(api_app, "llm", SimpleNamespace(model_id="coder-3b", list_available_models=lambda: ["fast-0.5b", "coder-3b"]))
    monkeypatch.setattr(api_app, "task_store", TaskStore())

    client = TestClient(api_app.app)
    h = client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["model"] == "coder-3b"
    assert h.json()["switching_enabled"] is True

    m = client.get("/api/v1/models")
    assert m.status_code == 200
    assert any(item["name"] == "coder-3b" and item["role"] == "task" for item in m.json()["models"])

    sub = client.post("/api/v1/chat", json={"prompt": "hi", "mode": "chat"})
    assert sub.status_code == 200
    tid = sub.json()["task_id"]

    cancel = client.post(f"/api/v1/tasks/{tid}/cancel")
    assert cancel.status_code == 200

    # Codex API update & readback
    upd = client.post("/api/v1/codex", json={"kind": "soul", "content": "# Arani Soul\n- Fast & safe\n"})
    assert upd.status_code == 200
    assert "Fast & safe" in client.get("/api/v1/codex").json()["codex"]["soul"]


def test_nl_cron_and_playbook_promotion(tmp_path):
    parsed = parse_natural_schedule("every 15 minutes")
    assert parsed["schedule_type"] == "interval"
    assert parsed["interval_seconds"] == 900

    sm = SkillManager(tmp_path / "skills")
    res = sm.promote_session_to_skill(
        name="fast-check",
        prompt="Verify python files quickly",
        answer="Ran check_python_syntax and pytest cleanly.",
        tags=["check_python_syntax", "run_pytest"],
    )
    assert res["saved"] is True
    assert (tmp_path / "skills" / "fast-check" / "SKILL.md").exists()


def test_surgical_patch_file_range_read_and_docgen(tmp_path):
    reg = build_registry(str(tmp_path), config={"execution": {"python_enabled": True, "pytest_enabled": True}})
    (tmp_path / "app.py").write_text("line1 = 1\nline2 = 2\nline3 = 3\n", encoding="utf-8")

    r = reg.execute("read_file_range", {"relative_path": "app.py", "start_line": 2, "end_line": 3})
    assert "2: line2 = 2" in r["content"]
    assert r["sha256"]

    patched = reg.execute("patch_file", {
        "relative_path": "app.py",
        "old_text": "line2 = 2",
        "new_text": "line2 = 42",
        "expected_current_sha256": r["sha256"],
    })
    assert patched["patched"] is True
    assert "line2 = 42" in (tmp_path / "app.py").read_text(encoding="utf-8")

    # Zero-dependency fallback document generation writes strictly inside workspace
    assert reg.execute("document_create_workbook", {})["success"] is True
    assert reg.execute("document_add_sheet", {"sheet_name": "Metrics"})["success"] is True
    assert reg.execute("document_add_data", {"sheet_name": "Metrics", "data": [["Item", "Score"], ["Arani", 99]]})["success"] is True
    saved = reg.execute("document_save_workbook", {"output_path": "reports/metrics.xlsx"})
    assert saved["success"] is True
    assert (tmp_path / "reports" / "metrics.xlsx").is_file()


@pytest.fixture
def terminal_workspace(monkeypatch, tmp_path):
    import arani

    (tmp_path / "config.yaml").write_bytes((Path(arani.__file__).parent / "config.yaml").read_bytes())
    monkeypatch.setattr(arani, "__file__", str(tmp_path / "arani.py"))
    monkeypatch.setenv("ARANI_NO_MEMORY", "1")


def test_terminal_slash_commands_and_multi_turn_history(terminal_workspace, monkeypatch, tmp_path):
    import arani

    entered = iter(["/help", "/models", "/codex", "/clear", "hi", "Explain gravity", "exit"])
    outputs = []

    class FakeConsole:
        def print(self, *args, **kwargs):
            outputs.append(str(args[0]) if args else "")

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeChatLLM:
        def __init__(self):
            self.model_id = "qwen2.5-0.5b"
            self.model_pattern = "qwen2.5-0.5b"
            self.calls = []

        def list_available_models(self):
            return ["qwen2.5-0.5b", "qwen2.5-coder-3b"]

        def chat(self, messages, **kwargs):
            self.calls.append(messages)
            return "Hello from Arani Terminal!"

    fake_llm = FakeChatLLM()
    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniLLM", lambda **kwargs: fake_llm)
    monkeypatch.setattr(arani, "AraniRouter", lambda: SimpleNamespace(classify=lambda t: {"intent": "CHAT"}))

    arani._run_cli()
    assert len(fake_llm.calls) == 1
    assert fake_llm.calls[0][0] == {"role": "user", "content": "hi"}
    assert fake_llm.calls[0][-1]["content"] == "Explain gravity"


def test_slash_mode_inline_prompt_suggestion_and_nl_toggle(terminal_workspace, monkeypatch):
    import arani

    entered = iter(["/f", "/fast what's 5 multplies by 12", "turn of the fast mode", "exit"])
    outputs = []
    classified = []

    class FakeConsole:
        def print(self, *args, **kwargs):
            outputs.append(str(args[0]) if args else "")

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeChatLLM:
        def __init__(self):
            self.model_id = "qwen2.5-0.5b"
            self.model_pattern = "qwen2.5-0.5b"
            self.calls = []

        def list_available_models(self):
            return ["qwen2.5-0.5b", "qwen2.5-coder-3b"]

        def chat(self, messages, **kwargs):
            self.calls.append(messages)
            return "60"

    fake_llm = FakeChatLLM()
    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniLLM", lambda **kwargs: fake_llm)
    monkeypatch.setattr(
        arani,
        "AraniRouter",
        lambda: SimpleNamespace(classify=lambda t: (classified.append(t), {"intent": "QUESTION"})[1]),
    )

    arani._run_cli()
    joined = "\n".join(outputs)
    assert "Did you mean /fast?" in joined
    assert "/fast mode: ON" in joined
    assert "/fast mode: OFF" in joined
    assert classified == ["what's 5 multplies by 12"]
    assert len(fake_llm.calls) == 1


def test_advanced_desktop_window_and_launcher_efficiency(monkeypatch):
    from tools.advanced_desktop_tools import (
        ActiveWindowScreenshot,
        ApplicationLauncher,
        WindowManager,
        get_advanced_desktop_tools,
    )

    tools = get_advanced_desktop_tools()
    assert "list_windows" in tools
    assert "find_window" in tools

    wm = WindowManager()
    monkeypatch.setattr(
        wm,
        "get_all_windows",
        lambda title_filter=None, limit=50: {
            "success": True,
            "windows": [{"title": "Calculator", "x": 10, "y": 20, "width": 300, "height": 400}]
            if not title_filter or "calc" in title_filter.lower()
            else [],
            "count": 1 if not title_filter or "calc" in title_filter.lower() else 0,
        },
    )
    assert wm.find_window("calc")["success"] is True
    assert wm.find_window("nonexistent")["success"] is False
    assert wm.minimize_window(title="__definitely_missing_window_xyz__")["success"] is False

    cap = ActiveWindowScreenshot()
    monkeypatch.setattr(cap.window_manager, "focus_window", lambda title: {"success": False, "error": "not found"})
    assert cap.capture_window_by_title("__missing__")["success"] is False

    launcher = ApplicationLauncher()
    assert launcher.launch_application("__no_such_exe_xyz__.exe")["success"] is False


def test_dream_batch_notes_and_skill_loader_mtime_cache(tmp_path):
    import os
    from memory.arani_profile import AraniProfileStore
    from skills.loader import SkillLoader

    store = AraniProfileStore(tmp_path / "memory")
    added = store.append_notes("memory", ["prefer concise python", "prefer concise python", "use pytest"])
    assert added == 2
    mem_text = store.read_all()["memory"]
    assert "prefer concise python" in mem_text
    assert "use pytest" in mem_text

    lib = tmp_path / "skills"
    skill_dir = lib / "sample-skill"
    skill_dir.mkdir(parents=True)
    skill_md = skill_dir / "SKILL.md"
    skill_md.write_text("---\nname: sample-skill\ndescription: First desc\ntags: []\n---\nBody 1\n", encoding="utf-8")

    loader = SkillLoader(lib)
    first = loader.discover()
    second = loader.discover()
    assert len(first) == 1
    assert first[0] is second[0]

    skill_md.write_text("---\nname: sample-skill\ndescription: Updated desc\ntags: []\n---\nBody 2\n", encoding="utf-8")
    os.utime(skill_md, (skill_md.stat().st_atime + 2, skill_md.stat().st_mtime + 2))
    third = loader.discover()
    assert third[0].description == "Updated desc"


def test_dag_continuous_scheduling_and_mcp_schemas():
    import time
    import json
    from integrations.mcp import server as arani_mcp_serve
    from core.agent_dispatcher import AgentDispatcher
    from core.agent_registry import AgentRegistry
    from core.task_delegator import TaskAssignment
    from tools.registry import ToolRegistry

    reg = AgentRegistry()
    timestamps: dict[int, float] = {}

    def fast_or_slow_handler(desc: str, ctx: dict):
        step = ctx.get("step_number")
        if step == 2:
            time.sleep(0.18)
        timestamps[step] = time.monotonic()
        return {"step": step}

    reg.register(name="dev", description="Developer", capabilities=["coding"], handler=fast_or_slow_handler)
    dispatcher = AgentDispatcher(reg)
    assignments = [
        TaskAssignment(step_number=1, agent_name="dev", action="code", capability="coding", description="fast", depends_on=[]),
        TaskAssignment(step_number=2, agent_name="dev", action="code", capability="coding", description="slow", depends_on=[]),
        TaskAssignment(step_number=3, agent_name="dev", action="code", capability="coding", description="after 1", depends_on=[1]),
    ]
    res = dispatcher.dispatch_dag(assignments)
    assert res.is_successful
    assert timestamps[3] < timestamps[2]
    assert len(res.context.get("execution_results", [])) == 3

    tool_reg = ToolRegistry()

    def sample_tool(query: str, limit: int = 5) -> dict:
        return {"query": query, "limit": limit}

    tool_reg.register("sample_tool", "Sample", sample_tool)
    listed = arani_mcp_serve._handle(tool_reg, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    schema = listed["result"]["tools"][0]["inputSchema"]
    assert schema["properties"]["query"]["type"] == "string"
    assert schema["properties"]["limit"]["type"] == "integer"
    assert schema["required"] == ["query"]

    called = arani_mcp_serve._handle(
        tool_reg,
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "sample_tool", "arguments": {"query": "hi"}}},
    )
    assert json.loads(called["result"]["content"][0]["text"]) == {"query": "hi", "limit": 5}
    assert arani_mcp_serve._handle(tool_reg, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_pptx_relative_path_default_save_and_single_step_plan(tmp_path):
    from core.planner import AraniPlanner
    from core.verification import CompletionVerifier
    from tools.document_generation_tools import PowerPointGenerator
    from tools.filesystem import AraniFilesystem

    plan = AraniPlanner().create_plan("Create a PowerPoint presentation demo.pptx with a title slide saying Arani Demo")
    assert len(plan.steps) == 1
    assert plan.steps[0].action == "write"

    fs = AraniFilesystem(tmp_path)
    gen = PowerPointGenerator(filesystem=fs)
    assert gen.create_presentation(title="Arani Demo", relative_path="demo.pptx")["success"] is True
    assert gen.add_title_slide(title="Arani Demo", relative_path="demo.pptx")["success"] is True
    saved = gen.save_presentation()
    assert saved["success"] is True
    assert (tmp_path / "demo.pptx").is_file()

    verifier = CompletionVerifier(minimum_successful_actions=1, block_on_unresolved_failures=True)
    vr = verifier.verify([
        {"action": "document_save_presentation", "arguments": {}, "status": "failed", "result": "missing output_path"},
        {"action": "document_save_presentation", "arguments": {"output_path": "demo.pptx"}, "status": "success", "result": "ok"},
    ])
    assert vr.passed is True

    import zipfile
    import xml.etree.ElementTree as ET
    from core.workflow_evidence import DeveloperStageTracker

    tracker = DeveloperStageTracker("Create a PowerPoint presentation demo2.pptx with a title slide saying Arani Demo")
    assert tracker.is_developer_task is False

    gen.add_text_slide(title="Key Highlights", bullets=["Local-first AI", "16:9 Widescreen OpenXML", "Zero cloud lock-in"])
    out2 = tmp_path / "styled_demo.pptx"
    assert gen.save_presentation(output_path=str(out2))["success"] is True
    with zipfile.ZipFile(out2, "r") as zf:
        names = set(zf.namelist())
        for required_part in (
            "[Content_Types].xml",
            "_rels/.rels",
            "ppt/presentation.xml",
            "ppt/_rels/presentation.xml.rels",
            "ppt/slideMasters/slideMaster1.xml",
            "ppt/slideLayouts/slideLayout1.xml",
            "ppt/theme/theme1.xml",
            "ppt/slides/slide1.xml",
            "ppt/slides/_rels/slide1.xml.rels",
            "ppt/slides/slide2.xml",
            "ppt/slides/_rels/slide2.xml.rels",
        ):
            assert required_part in names
        for name in names:
            if name.endswith(".xml") or name.endswith(".rels"):
                ET.fromstring(zf.read(name))
        assert "Arani Demo" in zf.read("ppt/slides/slide1.xml").decode("utf-8")
        assert "Key Highlights" in zf.read("ppt/slides/slide2.xml").decode("utf-8")

    # Binary inspect_file / read_file on .pptx must not crash with UnicodeDecodeError
    from tools.developer_tools import DeveloperTools
    dev = DeveloperTools(fs)
    inspected = dev.inspect_file("styled_demo.pptx")
    assert inspected["binary"] is True
    assert "Binary file" in fs.read_file("styled_demo.pptx")

    # create_presentation(overwrite=True) must not fail
    assert gen.create_presentation(title="Quantum", relative_path="q.pptx", overwrite=True)["success"] is True

    # Sibling DOCX / XLSX / Verifier coverage
    from core.router import AraniRouter
    from tools.asset_builders import WorkspaceAssetBuilders
    from tools.document_generation_tools import ExcelGenerator

    assert AraniRouter().classify("make me a word document about quantum computing")["intent"] == "TASK"
    assert len(AraniPlanner().create_plan("make me a word document about quantum computing").steps) == 1
    assert DeveloperStageTracker("make me a word document about quantum computing").is_developer_task is False

    xgen = ExcelGenerator(filesystem=fs)
    assert xgen.create_workbook(relative_path="metrics.xlsx", overwrite=True)["success"] is True
    assert xgen.add_sheet("Summary")["success"] is True
    assert xgen.add_data("Summary", rows=[["A", 10], ["B", 20]])["success"] is True
    assert xgen.save_workbook()["success"] is True
    assert (tmp_path / "metrics.xlsx").is_file()

    builders = WorkspaceAssetBuilders(fs)
    builders.create_xlsx_workbook("formula.xlsx", sheets=[{"name": "S1", "rows": [[1, 2, "=SUM(A1:B1)"]]}])
    with zipfile.ZipFile(tmp_path / "formula.xlsx", "r") as xzf:
        assert "<f>SUM(A1:B1)</f>" in xzf.read("xl/worksheets/sheet1.xml").decode("utf-8")

    vr2 = verifier.verify([
        {"action": "inspect_file", "arguments": {"relative_path": "q.pptx"}, "status": "failed", "result": "binary"},
        {"action": "extract_pptx_text", "arguments": {"relative_path": "q.pptx"}, "status": "success", "result": "ok"},
    ])
    assert vr2.passed is True


def test_remote_http_mcp_fail_closed_and_zapier_env(tmp_path, monkeypatch):
    from core.env_setup import SUPPORTED_SERVICES
    from core.mcp_client import RemoteMCPClient
    from integrations.mcp.runtime import create_mcp_manager

    assert "zapier" in SUPPORTED_SERVICES

    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "security:\n  allow_network: false\nmcp:\n  enabled: true\n  servers:\n"
        "    - name: zapier\n      transport: http\n      url: https://mcp.zapier.com/api/v1/connect\n"
        "      enabled: true\n      allowed_tools: [discover_zapier_actions]\n      trusted_read_only_tools: [discover_zapier_actions]\n",
        encoding="utf-8",
    )
    assert create_mcp_manager(cfg) is None

    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("allow_network: false", "allow_network: true"),
        encoding="utf-8",
    )
    mgr = create_mcp_manager(cfg)
    assert mgr is not None and "zapier" in mgr.configs

    client = RemoteMCPClient("https://mcp.zapier.com/api/v1/connect", bearer_token="tok")
    monkeypatch.setattr(
        client,
        "_post",
        lambda path, payload: (
            {"jsonrpc": "2.0", "id": payload.get("id"), "result": {"tools": [{"name": "discover_zapier_actions"}]}}
            if payload.get("method") == "tools/list"
            else {"jsonrpc": "2.0", "id": payload.get("id"), "result": {"content": [{"type": "text", "text": "ok"}]}}
        ),
    )
    assert client.list_tools() == [{"name": "discover_zapier_actions"}]
    assert client.call_tool("discover_zapier_actions", {}) == [{"type": "text", "text": "ok"}]


def test_onboarding_guides_and_multimodel_config_restored(monkeypatch):
    import yaml
    from pathlib import Path
    from core.env_setup import SERVICE_GUIDES, SUPPORTED_SERVICES
    import arani

    assert set(SUPPORTED_SERVICES).issubset(set(SERVICE_GUIDES))
    assert "https://mcp.zapier.com/" in SERVICE_GUIDES["zapier"]

    cfg = yaml.safe_load((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["model"]["model_switching"]["enabled"] is True
    assert cfg["model"]["chat_model"] == "qwen2.5-1.5b-instruct-generic-gpu:4"
    assert cfg["model"]["roles"]["router"] == "qwen2.5-0.5b-instruct-generic-gpu:4"
    assert cfg["model"]["task_model"] == "qwen2.5-coder-3b-instruct-generic-gpu:2"

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    monkeypatch.setattr(arani.Prompt, "ask", lambda *a, **kw: "")

    mr = SimpleNamespace(get_model_info=lambda: {})
    arani._handle_slash_command("/connect zapier", mr, [], None, REPO_ROOT)
    arani._handle_slash_command("/plugins list", mr, [], None, REPO_ROOT)
    arani._handle_slash_command("/skills", mr, [], None, REPO_ROOT)
    joined = "\n".join(str(x) for x in printed)
    assert "mcp.zapier.com" in joined
    assert "/plugins init" in joined
    assert "/learn <name>" in joined


def test_web_research_single_step_plan_and_delegation():
    from core.planner import AraniPlanner
    from core.task_delegator import TaskDelegator
    from agents.bootstrap import _create_execution_agents, _register_agents
    from core.agent_registry import AgentRegistry

    plan = AraniPlanner().create_plan(
        "okay, since i have given access to the internet can you find the latest information of indian stock market last hour"
    )
    assert len(plan.steps) == 1
    assert plan.steps[0].action == "research"

    reg = AgentRegistry()
    _register_agents(reg, _create_execution_agents())
    delegation = TaskDelegator(reg).delegate(plan)
    assert not delegation.unassigned
    assert delegation.assignments[0].agent_name == "ResearchAgent"


def test_router_routes_current_year_query_to_web_research():
    from core.router import AraniRouter

    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for current-year web query")

    res = AraniRouter(llm=BoomLLM()).classify("tell me about delimitation bill 2026")
    assert res["intent"] == "TASK"
    assert res["feature"] == "web_research"


def test_obscura_browser_integration(monkeypatch):
    from pathlib import Path
    import subprocess
    from tools.browser_intelligence import BrowserIntelligence

    obscura_bin = REPO_ROOT / "bin/obscura.exe"
    if not obscura_bin.is_file():
        pytest.skip("optional local binary bin/obscura.exe not installed")
    bi = BrowserIntelligence()
    assert bi.render_webpage("http://127.0.0.1", browser="obscura")["success"] is False

    monkeypatch.setattr(bi.web, "inspect_url_safety", lambda url: {"safe": True, "reason": "ok"})
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout="# Hello Obscura\nRendered content", stderr=""),
    )
    rendered = bi.render_webpage("https://example.com", browser="obscura")
    assert rendered["success"] is True
    assert rendered["browser"] == "obscura"
    assert "Hello Obscura" in rendered["content"]
    assert rendered["content_is_untrusted"] is True


def test_terminal_ui_renders_clean_task_report_and_footer(terminal_workspace, monkeypatch, tmp_path):
    # This fixture stubs the legacy CLI web handler.
    (tmp_path / "config.yaml").write_text("agent: {runtime: orchestrator}\nsecurity: {allow_network: true, web_research_enabled: true}")
    import arani

    entered = iter(["search the web for example", "exit"])
    printed = []

    class FakeConsole:
        def print(self, obj="", *args, **kwargs):
            printed.append(getattr(obj, "renderable", str(obj)))

        def input(self, *args, **kwargs):
            return next(entered)

    class FakeChatLLM:
        model_id = "qwen2.5-0.5b"
        model_pattern = "qwen2.5-0.5b"

        def list_available_models(self):
            return ["qwen2.5-0.5b"]

    monkeypatch.setattr(arani, "console", FakeConsole())
    monkeypatch.setattr(arani, "AraniLLM", lambda **kwargs: FakeChatLLM())
    monkeypatch.setattr(arani, "AraniRouter", lambda: SimpleNamespace(classify=lambda t: {"intent": "TASK", "feature": "web_research"}))
    monkeypatch.setattr(arani, "_create_shadow_checkpoint", lambda *a, **kw: None)

    from tools.web_intelligence import WebIntelligence
    monkeypatch.setattr(
        WebIntelligence,
        "web_search",
        lambda self, q, max_results=5: {"results": [{"title": "Example", "url": "https://example.com", "snippet": "Sample snippet"}]},
    )
    FakeChatLLM.chat = lambda self, **kw: "Grounded summary from Example."

    arani._run_cli()
    joined = "\n".join(str(p) for p in printed)
    assert "Grounded summary from Example." in joined
    assert "[1] Example — https://example.com" in joined
    assert "TASK (completed)" in joined
    assert "1 sources" in joined


def test_higgsfield_integration_and_studio_command(monkeypatch):
    from pathlib import Path
    from core.env_setup import SERVICE_GUIDES, SUPPORTED_SERVICES
    from tools.higgsfield_tools import higgsfield_generate, higgsfield_status
    import tools.higgsfield_tools as hf
    import arani

    assert "higgsfield" in SUPPORTED_SERVICES
    assert "higgsfield" in SERVICE_GUIDES
    if not (REPO_ROOT / "integrations/open-higgsfield/package.json").is_file():
        pytest.skip("optional local integration open-higgsfield not installed")

    monkeypatch.setenv("ARANI_HIGGSFIELD_KEY", "id123:sec456")
    monkeypatch.setenv("HF_API_BASE_URL", "https://platform.higgsfield.ai")
    monkeypatch.setattr(hf, "_request_json", lambda m, u, k, p=None: {"method": m, "url": u, "payload": p})

    gen = higgsfield_generate("flux-pro", "a cybernetic arani", aspect_ratio="16:9")
    assert gen["method"] == "POST"
    assert gen["url"] == "https://platform.higgsfield.ai/flux-pro"
    st = higgsfield_status("req_abc")
    assert st["url"] == "https://platform.higgsfield.ai/requests/req_abc/status"

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    mr = SimpleNamespace(get_model_info=lambda: {})
    assert arani._handle_slash_command("/studio", mr, [], None, REPO_ROOT) is True
    assert "integrations" in "\n".join(str(x) for x in printed)


def test_cloudflare_plugin_skills_and_mcp_installed():
    from pathlib import Path
    from core.env_setup import SERVICE_GUIDES, SUPPORTED_SERVICES
    from integrations.plugins.manager import PluginManager
    from skills.loader import SkillLoader

    assert "cloudflare" in SUPPORTED_SERVICES
    assert "cloudflare" in SERVICE_GUIDES
    pm = PluginManager(REPO_ROOT / "plugins", REPO_ROOT / "data/arani_plugins.json")
    val = pm.validate("cloudflare")
    assert val["valid"] is True
    assert (REPO_ROOT / "plugins/cloudflare/skills/cloudflare/SKILL.md").is_file()


def test_bla_agents_installed_and_workspace_contained(tmp_path, monkeypatch):
    from pathlib import Path
    import subprocess
    import yaml
    from tools.bla_tools import BLATools
    from tools.filesystem import AraniFilesystem, WorkspaceViolationError

    if not (REPO_ROOT / "integrations/bla-agents/node_modules/.bin/bla-agents.cmd").is_file():
        pytest.skip("optional local integration bla-agents not installed")
    cfg = yaml.safe_load((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert any(s["name"] == "bla" for s in cfg["mcp"]["servers"])

    bla = BLATools(AraniFilesystem(tmp_path))
    with pytest.raises(WorkspaceViolationError):
        bla.bla_audit("../outside")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout='{"exposureScore": 12}', stderr=""),
    )
    res = bla.bla_audit(".")
    assert res["success"] is True
    assert res["result"]["exposureScore"] == 12


def test_trufflehog_installed_and_redacts_secrets(tmp_path, monkeypatch):
    from pathlib import Path
    import subprocess
    from tools.filesystem import AraniFilesystem, WorkspaceViolationError
    from tools.trufflehog_tools import TruffleHogTools

    if not (REPO_ROOT / "bin/trufflehog.exe").is_file():
        pytest.skip("optional local binary bin/trufflehog.exe not installed")
    th = TruffleHogTools(AraniFilesystem(tmp_path))
    with pytest.raises(WorkspaceViolationError):
        th.trufflehog_scan("../outside")

    sample_json = (
        '{"DetectorName":"AWS","Verified":false,"Raw":"AKIAIOSFODNN7EXAMPLE",'
        '"SourceMetadata":{"Data":{"Filesystem":{"file":"app.py","line":4}}}}\n'
    )
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=sample_json, stderr=""),
    )
    res = th.trufflehog_scan(".")
    assert res["success"] is True
    assert res["finding_count"] == 1
    assert "AKIAIOSFODNN7EXAMPLE" not in str(res)
    assert res["findings"][0]["detector"] == "AWS"


def test_scout_installed_and_tool_contract(monkeypatch):
    from pathlib import Path
    import subprocess
    from core.env_setup import SERVICE_GUIDES, SUPPORTED_SERVICES
    from tools.scout_tools import ScoutTools

    assert "scout" in SUPPORTED_SERVICES
    assert "scout" in SERVICE_GUIDES
    if not (REPO_ROOT / "integrations/Scout/scout.py").is_file() or not (REPO_ROOT / "integrations/Scout/.venv/Scripts/python.exe").is_file():
        pytest.skip("optional local integration Scout not installed")

    scout = ScoutTools()
    with pytest.raises(ValueError, match="Unsupported platform"):
        scout.scout_scrape_profile("myspace", "tom")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout='{"username": "octocat", "followers": 100}', stderr=""),
    )
    res = scout.scout_scrape_profile("github", "octocat")
    assert res["success"] is True
    assert res["profile"]["username"] == "octocat"
    assert res["content_is_untrusted"] is True


def test_astryx_installed_and_tool_contract(tmp_path, monkeypatch):
    from pathlib import Path
    import subprocess
    from skills.loader import SkillLoader
    from tools.astryx_tools import AstryxTools
    from tools.filesystem import AraniFilesystem, WorkspaceViolationError

    if not (REPO_ROOT / "integrations/astryx/README.md").is_file() or not (REPO_ROOT / "integrations/astryx-cli/node_modules/.bin/astryx.cmd").is_file():
        pytest.skip("optional local integration astryx not installed")
    skill = SkillLoader().load("astryx")
    assert skill.name == "astryx"

    astryx = AstryxTools(AraniFilesystem(tmp_path))
    with pytest.raises(WorkspaceViolationError):
        astryx.astryx_cli("search", ["button"], relative_path="../outside")
    with pytest.raises(ValueError, match="Unsupported Astryx command"):
        astryx.astryx_cli("rm-rf")

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(
            returncode=0,
            stdout='{"apiVersion":"1","type":"search","data":{"query":"button","results":[]}}',
            stderr="",
        ),
    )
    res = astryx.astryx_cli("search", ["button"])
    assert res["success"] is True
    assert res["result"]["type"] == "search"


def test_llm_tool_schemas_and_verifier_research_warnings():
    from core.llm import AraniLLM
    from core.verification import CompletionVerifier

    schemas = AraniLLM._openai_tool_schemas([{
        "name": "search",
        "description": "x" * 300,
        "parameters": {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
    }])
    assert len(schemas[0]["function"]["description"]) == 200
    assert schemas[0]["function"]["parameters"]["required"] == ["q"]

    verifier = CompletionVerifier(minimum_successful_actions=1)
    vr = verifier.verify([{
        "action": "research_topic_ai",
        "status": "success",
        "signature": "research_topic_ai:q",
        "result": json.dumps({
            "report_quality": "needs_review",
            "quality_warnings": ["Claims require manual review."],
        }),
    }])
    assert vr.passed is True
    assert vr.warnings == ["Claims require manual review."]
    assert "Warnings: Claims require manual review." in str(vr)


def test_agent_relevance_scoping_and_research_recovery_map():
    from core.agent import AraniAgent
    from core.verification import CompletionVerifier

    tools = [
        {"name": "web_search", "description": "Search"},
        {"name": "desktop_click", "description": "Click"},
        {"name": "document_create_presentation", "description": "Create PPTX"},
        {"name": "web_navigate", "description": "Navigate"},
    ]
    scoped = AraniAgent._scope_by_relevance(tools, "summarize latest AI news")
    assert [t["name"] for t in scoped] == ["web_search"]

    doc_scoped = AraniAgent._scope_by_relevance(tools, "build a pptx presentation")
    assert {t["name"] for t in doc_scoped} == {"web_search", "document_create_presentation"}

    verifier = CompletionVerifier(minimum_successful_actions=1)
    vr = verifier.verify([
        {"action": "web_search", "status": "failed", "signature": "web_search:q1"},
        {"action": "research_topic_ai", "status": "success", "signature": "research_topic_ai:q1"},
    ])
    assert vr.passed is True


def test_benchmark_check_memory_filter_and_telemetry_ttl(tmp_path):
    import asyncio
    from memory.arani_profile import AraniProfileStore
    from tests.acceptance.benchmark_tasks import BENCHMARK_TASKS
    from tests.acceptance.run_benchmark import BenchmarkRunner
    from ui.telemetry import workspace_stats

    conv_001 = next(t for t in BENCHMARK_TASKS if t.task_id == "conv_001")
    runner = BenchmarkRunner()
    assert asyncio.run(runner.score_result(conv_001, "The answer is 425.")) == 1.0
    assert asyncio.run(runner.score_result(conv_001, "I do not know.")) == 0.0

    store = AraniProfileStore(tmp_path / "mem")
    store.append_note("memory", "Solved 'bad' -> {'status': 'completed'}")
    store.append_note("memory", "Prefer concise answers")
    snippet = store.context_snippet()
    assert "] Solved '" not in snippet
    assert "Prefer concise answers" in snippet

    (tmp_path / "a.txt").write_text("hi", encoding="utf-8")
    first = workspace_stats(tmp_path)
    (tmp_path / "b.txt").write_text("hi", encoding="utf-8")
    second = workspace_stats(tmp_path)
    assert second == first  # cached within 5s TTL


def test_cloud_llm_opt_in_and_env_services(monkeypatch):
    from core.env_setup import SUPPORTED_SERVICES
    from core.llm import AraniLLM

    AraniLLM.clear_cache()

    for svc in ("groq", "huggingface", "openrouter", "openai", "gemini"):
        assert svc in SUPPORTED_SERVICES

    # Local endpoint validator remains strictly local HTTP
    with pytest.raises(ValueError, match="HTTP"):
        AraniLLM._validate_local_endpoint("https://api.groq.com/openai/v1")

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_123")
    monkeypatch.setattr(
        "yaml.safe_load",
        lambda _f: {
            "security": {"allow_network": True},
            "model": {"cloud": {"enabled": True, "provider": "groq", "model": "llama-3.3-70b-versatile"}},
        },
    )
    client = AraniLLM()
    assert client.base_url == "https://api.groq.com/openai/v1"
    assert client.model_id == "llama-3.3-70b-versatile"
