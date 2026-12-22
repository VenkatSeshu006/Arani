"""Tests for Harness2-inspired recursive learning and ExperienceLibrary."""

from __future__ import annotations

from types import SimpleNamespace

from core.gateway import AraniGatewayHub
from core.harness_learning import (
    ExperienceLibrary,
    ExperienceReflector,
    propose_probe_compose,
)


def test_experience_library_record_retrieve_and_forget(tmp_path):
    lib = ExperienceLibrary(tmp_path / "harness_library")

    # Incomplete experience is rejected
    assert lib.record_experience("coding", "bad", cue="", lesson="x", evidence="y") is None

    saved = lib.record_experience(
        "coding",
        "fix-pytest-paths",
        cue="running pytest on CI with hardcoded local paths",
        lesson="Resolve repo files via Path(__file__).resolve().parents[1].",
        evidence="status=completed; 189 passed",
        confidence="high",
    )
    assert saved is not None and saved.is_file()
    index_text = (tmp_path / "harness_library" / "coding" / "INDEX.md").read_text(encoding="utf-8")
    assert "fix-pytest-paths.md" in index_text
    assert "Resolve repo files via Path(__file__).resolve().parents[1]." in index_text

    guidance = lib.retrieve_guidance(domain="coding", query="pytest hardcoded paths")
    assert "Resolve repo files via Path(__file__).resolve().parents[1]." in guidance
    assert "[coding]" in guidance

    assert lib.forget("coding", "fix-pytest-paths") is True
    assert lib.list_entries("coding") == []


def test_experience_reflector_deterministic_and_llm(tmp_path):
    lib = ExperienceLibrary(tmp_path / "harness_library")
    reflector = ExperienceReflector(lib)

    # Multi-step verified task -> records high-confidence lesson
    learned = reflector.reflect_and_record(
        "fix the failing unit tests in core",
        {
            "status": "completed",
            "plan": {"steps": [{"action": "implementation"}, {"action": "test"}]},
            "summary": {"completed_steps": 2, "total_steps": 2, "failed_steps": 0},
            "verification": {"records": [{"action": "test", "status": "passed"}]},
        },
        task_id="t1",
    )
    assert learned is not None
    assert learned["domain"] == "coding"
    assert learned["confidence"] == "high"

    # LLM-backed reflection overrides deterministic fallback when valid JSON returned
    fake_llm = SimpleNamespace(
        chat=lambda **kw: (
            '{"domain":"research","cue":"searching recent news",'
            '"lesson":"Retry with shorter keyword queries when initial search is empty.",'
            '"evidence":"2/2 sources returned","confidence":"high"}'
        )
    )
    llm_reflector = ExperienceReflector(lib, llm=fake_llm)
    learned_llm = llm_reflector.reflect_and_record(
        "search for latest news",
        {"status": "completed", "summary": {"completed_steps": 1, "total_steps": 1, "failed_steps": 0}},
        task_id="t2",
    )
    assert learned_llm is not None
    assert learned_llm["domain"] == "research"
    assert "shorter keyword queries" in learned_llm["lesson"]


def test_propose_probe_compose_selects_best_variant_and_saves(tmp_path):
    lib = ExperienceLibrary(tmp_path / "harness_library")

    def fake_probe(task: str, guidance: str) -> dict:
        if "minimal" in guidance:
            return {
                "status": "completed",
                "summary": {"completed_steps": 2, "total_steps": 2, "failed_steps": 0},
                "answer": "All tests passed.",
            }
        return {
            "status": "partial",
            "summary": {"completed_steps": 1, "total_steps": 2, "failed_steps": 1},
            "answer": "",
        }

    result = propose_probe_compose(
        "refactor parser cleanly",
        fake_probe,
        candidates=[
            ("inv1", "Explore broad changes first."),
            ("dom1", "Keep steps minimal and verify with tests."),
        ],
        library=lib,
        domain="coding",
        k=2,
    )
    assert result["best_label"] == "dom1"
    assert result["adopted_path"] is not None
    assert len(lib.list_entries("coding")) == 1


def test_gateway_learns_from_task_and_reuses_guidance(tmp_path):
    seen_contexts = []
    events = []

    class FakeOrchestrator:
        def run(self, text, context=None, thread_id=None):
            seen_contexts.append(context or {})
            return {
                "status": "completed",
                "plan": {"steps": [{"action": "implementation"}, {"action": "test"}]},
                "summary": {"completed_steps": 2, "total_steps": 2, "failed_steps": 0},
                "verification": {"records": [{"action": "test", "status": "passed"}]},
                "answer": "Implemented and tested.",
            }

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        orchestrator_factory=lambda: FakeOrchestrator(),
        config={"model": {"chat_model": "m1", "task_model": "m2", "model_switching": {"enabled": True}}},
    )

    hub.handle_request("fix the failing pytest test", mode="agent", event_callback=events.append)
    assert any(e.get("type") == "harness_lesson_learned" for e in events)
    assert len(hub.experience_library.list_entries("coding")) == 1

    hub.handle_request("fix another pytest bug", mode="agent")
    assert "experience_guidance" in seen_contexts[1]
    assert "implementation -> test" in seen_contexts[1]["experience_guidance"]


def test_harness_slash_command_lists_and_forgets(tmp_path, monkeypatch):
    import arani

    lib = ExperienceLibrary(tmp_path / "data" / "harness_library")
    lib.record_experience(
        "coding",
        "sample-lesson",
        cue="editing config",
        lesson="Validate YAML after edit.",
        evidence="status=completed",
    )

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    mr = SimpleNamespace(get_model_info=lambda: {})

    assert arani._handle_slash_command("/harness", mr, [], None, tmp_path) is True
    assert "Validate YAML after edit." in "\n".join(str(x) for x in printed)

    assert arani._handle_slash_command("/harness forget coding sample-lesson", mr, [], None, tmp_path) is True
    assert lib.list_entries() == []


def test_gateway_llm_reflection_and_harness_probe_command(tmp_path, monkeypatch):
    import arani
    import core.gateway as gw_mod

    class FakeLLM:
        def chat(self, **kw):
            return (
                '{"domain":"coding","cue":"running /harness probe",'
                '"lesson":"Prefer minimal edits verified by pytest.",'
                '"evidence":"probe completed with 0 failures","confidence":"high"}'
            )

    class FakeOrchestrator:
        def run(self, text, context=None, thread_id=None):
            return {
                "status": "completed",
                "summary": {"completed_steps": 1, "total_steps": 1, "failed_steps": 0},
                "answer": "Done.",
            }

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        llm_factory=lambda **kw: FakeLLM(),
        orchestrator_factory=lambda: FakeOrchestrator(),
        config={
            "model": {"chat_model": "m1", "task_model": "m2", "model_switching": {"enabled": True}},
            "harness_learning": {"llm_reflection": True},
        },
    )
    hub.handle_request("fix parser bug", mode="agent")
    entries = hub.experience_library.list_entries("coding")
    assert len(entries) == 1
    assert "minimal edits verified by pytest" in entries[0]["lesson"]

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    monkeypatch.setattr(gw_mod, "AraniGatewayHub", lambda **kw: hub)
    mr = SimpleNamespace(get_model_info=lambda: {})
    assert arani._handle_slash_command("/harness probe fix parser bug", mr, [], None, tmp_path) is True
    assert "Winner:" in "\n".join(str(x) for x in printed)


def test_router_polite_compare_and_benchmark_scoring():
    import asyncio
    from core.router import AraniRouter
    from tests.acceptance.benchmark_tasks import BenchmarkTask, TaskCategory
    from tests.acceptance.run_benchmark import BenchmarkRunner

    class BoomLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called")

    res = AraniRouter(llm=BoomLLM()).classify("Can you compare Python vs Go. List 3 pros and 3 cons")
    assert res["intent"] == "QUESTION"

    runner = BenchmarkRunner()
    conv_task = BenchmarkTask(
        task_id="conv_p",
        category=TaskCategory.CONVERSATION,
        name="Paragraphs",
        prompt="Explain X",
        description="3+ paragraphs",
        acceptance_criteria=["3+ paragraphs"],
        expected_duration_seconds=30,
    )
    assert asyncio.run(runner.score_result(conv_task, "Para one.\n\nPara two.\n\nPara three.")) == 1.0

    analysis_task = BenchmarkTask(
        task_id="ana_err",
        category=TaskCategory.DATA_ANALYSIS,
        name="Analysis error",
        prompt="Analyze min and max",
        description="stats",
        acceptance_criteria=["min", "max"],
        expected_duration_seconds=30,
    )
    assert asyncio.run(runner.score_result(analysis_task, "Cannot connect to Foundry Local: min max total", raw_result={"status": "failed"})) == 0.0


def test_planner_file_fast_path_and_auto_probe_recovery(tmp_path):
    from core.planner import AraniPlanner

    class UnexpectedLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called for simple file create")

    plan = AraniPlanner(UnexpectedLLM()).create_plan(
        "Create a file called 'test.txt' with content 'Hello Arani', then read it back and confirm the content"
    )
    assert len(plan.steps) == 1
    assert plan.steps[0].action == "write"

    calls = []

    class RecoveringOrchestrator:
        def run(self, text, context=None, thread_id=None):
            calls.append(context or {})
            if len(calls) == 1:
                return {"status": "planning_failed", "summary": {"completed_steps": 0, "total_steps": 0, "failed_steps": 0}}
            return {
                "status": "completed",
                "summary": {"completed_steps": 1, "total_steps": 1, "failed_steps": 0},
                "answer": "Recovered on probe.",
            }

    events = []
    hub = AraniGatewayHub(
        arani_root=tmp_path,
        orchestrator_factory=lambda: RecoveringOrchestrator(),
        config={
            "model": {"chat_model": "m1", "task_model": "m2", "model_switching": {"enabled": True}},
            "harness_learning": {"auto_probe_on_failure": True},
        },
    )
    res = hub.handle_request("fix tricky parser", mode="agent", event_callback=events.append)
    assert res["status"] == "completed"
    assert res["answer"] == "Recovered on probe."
    assert any(e.get("type") == "harness_auto_probe_recovered" for e in events)


def test_cloud_task_only_keeps_router_local(tmp_path, monkeypatch):
    import core.llm as llm_mod

    cfg = {
        "model": {
            "base_url": "http://127.0.0.1:64733/v1",
            "chat_model": "qwen2.5-0.5b-instruct-generic-gpu:4",
            "task_model": "qwen2.5-coder-3b-instruct-generic-gpu:2",
            "roles": {"router": "qwen2.5-0.5b-instruct-generic-gpu:4"},
            "cloud": {"enabled": True, "provider": "groq", "task_only": True},
        },
        "security": {"allow_network": True},
    }
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(llm_mod.AraniLLM, "_discover_foundry_endpoint", lambda self, u: u)
    monkeypatch.setattr(llm_mod.AraniLLM, "list_available_models", lambda self: ["qwen2.5-0.5b-instruct-generic-gpu:4"])

    import yaml
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    monkeypatch.setattr(llm_mod.Path, "resolve", lambda self: tmp_path / "core" / "llm.py" if "llm.py" in str(self) else self)

    # Directly verify task_only logic via _discover_model stub
    router_llm = llm_mod.AraniLLM(role="router")
    assert router_llm.base_url == "http://127.0.0.1:64733/v1"
    coder_llm = llm_mod.AraniLLM(role="coder")
    assert "api.groq.com" in coder_llm.base_url


def test_promote_to_skill_planner_fastpaths_and_vram_unload(tmp_path, monkeypatch):
    import arani
    import core.llm as llm_mod
    from core.planner import AraniPlanner
    from skills.loader import SkillLoader

    # 1. Harness2 -> SKILL.md promotion
    lib = ExperienceLibrary(tmp_path / "data" / "harness_library")
    lib.record_experience(
        "coding",
        "pytest-paths",
        cue="running pytest in CI",
        lesson="Use Path(__file__).resolve().parents[1].",
        evidence="1047 passed",
        confidence="high",
    )
    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    mr = SimpleNamespace(get_model_info=lambda: {})
    assert arani._handle_slash_command("/harness promote coding pytest-paths ci-paths", mr, [], None, tmp_path) is True
    skill = SkillLoader(tmp_path / "skills" / "library").load("ci-paths")
    assert skill.name == "ci-paths"
    assert "Path(__file__).resolve().parents[1]" in skill.instructions

    # 2. Planner deterministic fast-paths
    class UnexpectedLLM:
        def generate(self, **kwargs):
            raise AssertionError("LLM should not be called")

    p_inspect = AraniPlanner(UnexpectedLLM()).create_plan("Read and summarize the workspace file config.yaml")
    assert p_inspect.steps[0].action == "inspect"
    p_test = AraniPlanner(UnexpectedLLM()).create_plan("Run the pytest unit tests")
    assert p_test.steps[0].action == "test"

    # 3. AraniLLM unloads previous local model when switching
    unloaded = []
    monkeypatch.setattr(llm_mod.AraniLLM, "_unload_model", staticmethod(lambda mid: unloaded.append(mid) or True))
    llm_mod.AraniLLM._active_local_model = "qwen2.5-0.5b-instruct-generic-gpu:4"
    dummy = object.__new__(llm_mod.AraniLLM)
    dummy.base_url = "http://127.0.0.1:64733/v1"
    dummy.model_id = "qwen2.5-coder-3b-instruct-generic-gpu:2"
    dummy.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: "ok")))
    assert dummy._create_completion_with_autoload({"model": dummy.model_id}) == "ok"
    assert unloaded == ["qwen2.5-0.5b-instruct-generic-gpu:4"]
    llm_mod.AraniLLM._active_local_model = None


def test_cloud_auto_provider_and_ignores_local_model_override(tmp_path, monkeypatch):
    import yaml
    import core.llm as llm_mod

    cfg = {
        "model": {
            "base_url": "http://127.0.0.1:64733/v1",
            "chat_model": "qwen2.5-0.5b-instruct-generic-gpu:4",
            "task_model": "qwen2.5-coder-3b-instruct-generic-gpu:2",
            "cloud": {"enabled": True, "provider": "auto", "task_only": False},
        },
        "security": {"allow_network": True},
    }
    (tmp_path / "config.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    (tmp_path / ".env").write_text("OPENROUTER_API_KEY=or-test-123\n", encoding="utf-8")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(llm_mod.Path, "resolve", lambda self: tmp_path / "core" / "llm.py" if "llm.py" in str(self) else self)

    llm = llm_mod.AraniLLM(model_override="qwen2.5-coder-3b-instruct-generic-gpu:2")
    assert "openrouter.ai" in llm.base_url
    assert llm.model_id == "qwen/qwen-2.5-72b-instruct"


def test_negative_lesson_transfer_after_restart(tmp_path):
    lib = ExperienceLibrary(tmp_path)
    lib.record_experience("coding", "order", cue="sort numeric rows",
                          lesson="Cast values before sorting", evidence="pytest passed")
    for ok in (True, False, False, False):
        lib.evaluate_lesson("coding", "order", ok)
    assert not ExperienceLibrary(tmp_path).retrieve_guidance(domain="coding", query="sort numeric rows")
