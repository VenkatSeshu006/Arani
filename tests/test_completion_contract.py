from datetime import datetime, timezone
from types import SimpleNamespace
import pytest

from core.verification import result_problem
from core.scheduler.engine import SchedulerEngine
from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.worker import SchedulerWorker


@pytest.mark.parametrize("result", [
    {"status": "needs_review"}, {"layout_passed": False},
    {"status": "completed", "verification": {"status": "failed"}},
    {"exit_code": 1}, {"verified": False}, {"status": "partial"},
])
def test_scheduler_rejects_failed_outputs(tmp_path, result):
    assert result_problem(result)
    now = datetime.now(timezone.utc)
    store = SchedulerStore(tmp_path / "jobs.db")
    engine = SchedulerEngine(store=store, executor=lambda job: result, clock=lambda: now)
    job = ScheduledJob(name="quality", task="inspect", run_at=now.isoformat())
    engine.add_job(job)
    assert engine.run_pending()[0]["status"] == "failed"
    assert engine.run_pending() == []


def test_idle_only_maintenance():
    calls = []
    for busy, jobs in [(True, []), (False, [1]), (False, [])]:
        worker = SchedulerWorker(SimpleNamespace(run_pending=lambda limit: jobs),
                                 busy_check=lambda: busy, maintenance=lambda: calls.append(1))
        worker._stop_event.wait = lambda _: True
        worker._run()
    assert calls == [1]


def test_private_notes_excluded_from_background_summary(tmp_path):
    from memory.manager import MemoryManager
    from core.heartbeat import ProactiveHeartbeat
    folder = tmp_path / "memory"
    folder.mkdir()
    manager = MemoryManager(db_path=folder / "arani_memory.db")
    manager.remember("My confidential passcode is synthetic-marker-123", category="general")
    ProactiveHeartbeat(tmp_path).consolidate_memory_if_due()
    assert "synthetic-marker" not in (folder / "DREAMS.md").read_text(encoding="utf8")
    assert ProactiveHeartbeat(tmp_path).consolidate_memory_if_due() is None


def test_application_failure_is_not_a_successful_launch(monkeypatch):
    import sys
    from tools import advanced_desktop_tools as desktop
    monkeypatch.setattr(desktop.subprocess, "Popen",
                        lambda args: SimpleNamespace(pid=12, poll=lambda: 3))
    result = desktop.ApplicationLauncher().launch_application(sys.executable)
    assert not result["success"] and result["exit_code"] == 3


def test_terminal_rejects_contradictory_launch(monkeypatch):
    from core.frontdoor import handle_message
    from tools.advanced_desktop_tools import ApplicationLauncher
    monkeypatch.setattr(ApplicationLauncher, "launch_application",
                        lambda self, name: {"success": True, "verified": False})
    response = handle_message("Open Notepad", "cli", "local", hub=SimpleNamespace(config={}))
    assert response["status"] == response["result"]["status"] == "needs_review"


def test_research_rejects_invented_citation_number(tmp_path):
    from core.pi_runtime import PiAgentRuntime
    from tools.registry import ToolRegistry
    registry = ToolRegistry()
    sources = [{"url": f"https://source{i}.example.org/", "title": "Recycling"} for i in range(3)]
    for name in ("web_search", "search_news"):
        registry.register(name, name, lambda query, max_results: {"success": True, "results": sources})
    model = SimpleNamespace(chat=lambda **kwargs: "Unverified statement [99].")
    response = PiAgentRuntime(llm=model, registry=registry, arani_root=tmp_path).run("Research recycling")
    assert response["status"] == "needs_review"
    assert "[99]" not in response["answer"]
    assert all(item["url"] in response["answer"] for item in sources)


def test_strict_claim_matches_only_its_source():
    from core.verified_tasks import grounded_claims
    passages = ["Production is 20 units per month.", "Production increased in March."]
    assert grounded_claims('"Production is 20 units per month." [1]', passages)
    assert not grounded_claims('"Production is 20 units per month." [2]', passages)
    assert not grounded_claims('"Production is 200 units per month." [1]', passages)


def test_small_model_feedback_is_scoped(monkeypatch):
    monkeypatch.setattr("core.budget.free_memory_gib", lambda: 4.0)
    from core.model_router import ModelRouter, RequestType
    router = ModelRouter({"model": {"chat_model": "small", "task_model": "big",
                                    "model_switching": {"enabled": True}, "routing": {"adaptive_enabled": True}}})
    for _ in range(2):
        router.record_task_outcome("Shorten this message", "small", "incomplete")
    assert router.select_model(RequestType.TASK, "Shorten another message") == "big"
    assert router.confirm_task_switch() == "big"
    assert router.select_model(RequestType.TASK, "Translate this sentence") == "small"


def test_windows_worker_has_exclusive_ownership(tmp_path):
    import os
    if os.name != "nt":
        pytest.skip("Windows scheduler")
    store = SchedulerStore(tmp_path / "db")
    engine = SimpleNamespace(store=store, run_pending=lambda **kwargs: [])
    a, b = SchedulerWorker(engine), SchedulerWorker(engine)
    try:
        assert a.start()
        assert not b.start()
        assert a.stop(2)
        assert b.start()
    finally:
        a.stop(2)
        b.stop(2)


def test_blank_office_page_rejected():
    from PIL import Image
    from tools.office_review import check_pixels
    with pytest.raises(ValueError):
        check_pixels(Image.new("RGB", (400, 300), "white"))


def test_registry_preserves_playback_request(tmp_path, monkeypatch):
    from tools.arani_tools import build_registry
    from tools import web_intelligence
    seen = []
    def observe(target, **kwargs):
        seen.append((target, kwargs))
        return {"success": False, "verified": False}
    monkeypatch.setattr(web_intelligence, "open_url_in_browser", observe)
    registry = build_registry(workspace_root=str(tmp_path), config={
        "security": {"allow_network": True, "web_research_enabled": True},
        "browser_profile_labels": {"brave": "Personal"}})
    request = "Play One Piece episode 5 on Crunchyroll in Brave in fullscreen"
    registry.execute("open_url", {"target": request})
    assert seen[0][0] == request
    assert "profile_labels" not in seen[0][1]


def test_task_contract_distinguishes_input_and_output():
    from core.verification.result_check import required_actions
    checks = required_actions("Create slides from sales.xlsx", "documents")
    assert checks == {"presentation": {"create_pptx_presentation"}}


def test_lesson_ranking_uses_outcomes_after_restart(tmp_path):
    from core.harness_learning import ExperienceLibrary
    lib = ExperienceLibrary(tmp_path)
    for name in ("first", "second"):
        lib.record_experience("coding", name, cue="pytest", lesson="Run tests before delivery.",
                              evidence="A test identified the problem.")
    lib.evaluate_lesson("coding", "second", True)
    selected = []
    ExperienceLibrary(tmp_path).retrieve_guidance(domain="coding", query="pytest", selected=selected)
    assert selected[0][1] == "second"


def test_background_memory_honors_privacy_switch(tmp_path, monkeypatch):
    from core.heartbeat import ProactiveHeartbeat
    from memory.manager import MemoryManager
    folder = tmp_path / "memory"
    folder.mkdir()
    MemoryManager(db_path=folder / "arani_memory.db")
    monkeypatch.setenv("ARANI_NO_MEMORY", "1")
    assert ProactiveHeartbeat(tmp_path).consolidate_memory_if_due() is None
    assert not (folder / "DREAMS.md").exists()


def test_nested_failure_wins_and_routes_recover(monkeypatch):
    monkeypatch.setattr("core.budget.free_memory_gib", lambda: 4.0)
    from core.verification import result_problem
    from core.model_router import ModelRouter, RequestType
    for field in ("verification", "visual_review", "validation"):
        assert result_problem({"status": "completed", field: {"status": "passed", "passed": False}})
    router = ModelRouter({"model": {"chat_model": "small", "task_model": "big",
                                    "model_switching": {"enabled": True}, "routing": {"adaptive_enabled": True}}})
    for _ in range(2):
        router.record_task_outcome("Translate hello", "small", "failed")
    assert router.select_model(RequestType.TASK, "Translate hello") == "big"
    router.confirm_task_switch()
    assert router.select_model(RequestType.TASK, "Translate goodbye") == "small"
    assert not router.classify_task_complexity("Translate and verify this")["low_risk"]
