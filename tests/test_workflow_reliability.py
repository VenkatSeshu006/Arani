import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from core.harness_learning import ExperienceLibrary
from core.step_plan import steps_for, execute_steps
from core.verified_tasks import _examples, source_passage


def test_explicit_workflows_only():
    assert not steps_for("1. example\n2. example")
    with pytest.raises(ValueError):
        steps_for("Workflow:\n1. first\n3. third")
    assert execute_steps(["one", "two"], None, None, lambda: True)["status"] == "cancelled"


@pytest.mark.asyncio
async def test_resume_after_restart(tmp_path, monkeypatch):
    import api.app as backend
    from api.task_store import TaskStore
    from ui.session_store import UISessionStore
    from fastapi import HTTPException

    calls = []
    def handle(instruction, **kwargs):
        calls.append(instruction)
        return {"answer": instruction, "status": "failed" if len(calls) == 2 else "completed"}

    def restore():
        store = TaskStore(persistence=UISessionStore(tmp_path / "session.db"))
        monkeypatch.setattr(backend, "task_store", store)
        return store

    store = restore()
    monkeypatch.setattr(backend, "llm", object())
    monkeypatch.setattr(backend, "orchestrator", None)
    monkeypatch.setattr(backend, "gateway", SimpleNamespace(handle_request=handle, _orchestrator_factory=None))
    prompt = "Workflow:\n1. first\n2. second\n3. third"
    tid = await store.create(prompt)
    await backend.execute_task_background(tid, prompt)
    store = restore()
    request = SimpleNamespace(headers={}, json=AsyncMock(return_value={"approved": True}))
    with pytest.raises(HTTPException) as error:
        await backend.resume_task_endpoint(tid, request)
    assert error.value.status_code == 409
    request.json.return_value["retry_step"] = 2
    await backend.resume_task_endpoint(tid, request)
    await asyncio.gather(*backend._background_tasks)
    assert calls == ["first", "second", "second", "third"]
    assert (await store.get(tid)).status == "completed"


def test_learning_counts_runs_and_verified_repairs(tmp_path):
    library = ExperienceLibrary(tmp_path)
    failure = {"tool": "run_pytest", "status": "failed"}
    library.track_outcomes("coding", [failure, failure], "failed")
    library.track_outcomes("coding", [failure, dict(failure, status="success")], "completed")
    row, = library.outcomes()
    assert (row["runs"], row["failures"], row["repairs"]) == (2, 2, 1)


def test_full_page_relevance():
    page = "unrelated content " * 2000 + "recycling aluminum saves energy"
    assert "aluminum" in source_passage(page, "aluminum recycling")
    assert not source_passage(page, "plastic pollution")


def test_independent_examples():
    assert "assert fib(0) == 0" in _examples("Fibonacci n=10 should return 55", "fib")
    checks = _examples("binary search find 3 in [2, 3] (expected index 1) missing value return -1", "search")
    assert len(checks) > 30
    assert "assert search([], 2) == -1" in checks


def test_repair_document(tmp_path):
    from core.pi_runtime import PiAgentRuntime
    model = Mock()
    model.chat.side_effect = ["Title\n[Name]", "Team guide\nRun the local test suite before changing code."]
    runtime = PiAgentRuntime(llm=model, config={"workspace": {"root": str(tmp_path)}})
    result = runtime.run("Create a Word document about testing named guide.docx")
    assert result["status"] == "completed"
    assert model.chat.call_count == 2
    assert (tmp_path / "guide.docx").is_file()


def test_packaged_entry_requires_permission(tmp_path):
    from integrations.capability_onboarding import CapabilityOnboarding
    repo = tmp_path / "example"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname="example"\n[project.scripts]\nexample="example:main"')
    service = CapabilityOnboarding(tmp_path / "arani")
    details = service.inspect("auto", str(repo))
    assert details["runtime"] == "python-entry" and details["valid"]
    with pytest.raises(PermissionError):
        service.install("auto", str(repo), approved=True, allow_network=False)


def test_cli_pi_default_and_end_of_input(monkeypatch, tmp_path):
    import arani
    from core.pi_runtime import PiAgentRuntime

    calls = []
    def run(self, text, **kwargs):
        calls.append(text)
        return {"status": "completed", "answer": "done", "agent": "PiAgentRuntime"}

    (tmp_path / "config.yaml").write_text("agent: {runtime: pi}")
    monkeypatch.setattr(arani, "__file__", str(tmp_path / "arani.py"))
    monkeypatch.setenv("ARANI_NO_MEMORY", "1")
    console = Mock()
    console.input.side_effect = ["Build a small feature", EOFError()]
    monkeypatch.setattr(arani, "console", console)
    monkeypatch.setattr(arani, "AraniRouter", lambda: SimpleNamespace(classify=lambda t: {"intent": "TASK"}))
    monkeypatch.setattr(arani, "AraniLLM", lambda **kw: SimpleNamespace(model_id="fake"))
    monkeypatch.setattr(PiAgentRuntime, "run", run)
    arani._run_cli()
    assert calls == ["Build a small feature"]
    assert console.input.call_count == 2


def test_cover_subtitle_is_not_a_content_bullet():
    from core.verified_tasks import VerifiedTask
    cover = '{"title":"Welcome","subtitle":"Start here"}'
    assert VerifiedTask.slide_rows(["[" + cover + "]"]) == [["Welcome", "Start here"]]
    assert not VerifiedTask.slide_rows(["[" + cover + "," + cover + "]"])


def test_foundry_transient_initialization(monkeypatch):
    import json
    from core.llm import AraniLLM
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd[2])
        ready = "start" in commands
        return SimpleNamespace(stdout=json.dumps({
            "running": ready, "state": "ready" if ready else "initializing",
            "webUrls": ["http://127.0.0.1:5555"]
        }))

    monkeypatch.setattr("core.llm.subprocess.run", run)
    monkeypatch.setattr("core.llm.time.sleep", lambda _: None)
    assert AraniLLM.ensure_foundry_ready() == "http://127.0.0.1:5555/v1"
    assert commands == ["status"] * 4 + ["start", "status"]


def test_webgpu_failure_reloads_once(monkeypatch):
    from core.llm import AraniLLM
    llm = AraniLLM.__new__(AraniLLM)
    llm.base_url = "http://127.0.0.1:5000/v1"
    llm.model_id = "test"
    monkeypatch.setattr(AraniLLM, "_active_local_model", None)
    llm.client = Mock()
    create = llm.client.chat.completions.create
    create.side_effect = [RuntimeError("WebGPU validation failed"), "ok"]
    llm._unload_model = Mock(return_value=True)
    llm._ensure_model_loaded = Mock(return_value=True)
    assert llm._create_completion_with_autoload({}) == "ok"
    llm._unload_model.assert_called_once_with("test")
    llm._ensure_model_loaded.assert_called_once_with("test")
    assert create.call_count == 2


def test_failed_render_keeps_previous_document(tmp_path, monkeypatch):
    from tools.artifact_checks import checked_office
    from zipfile import ZipFile
    target = tmp_path / "note.docx"
    target.write_bytes(b"previous version")
    monkeypatch.setenv("ARANI_OFFICE_REVIEW", "1")
    monkeypatch.setattr("tools.office_preview.render", Mock(side_effect=ValueError("blank page")))
    with pytest.raises(ValueError, match="blank page"):
        with checked_office(target) as draft:
            with ZipFile(draft, "w") as doc:
                doc.writestr("word/document.xml", "<document><t>Body</t></document>")
    assert target.read_bytes() == b"previous version"


def test_repeated_failures_promote_relevant_lesson_and_require_later_evidence(tmp_path):
    library = ExperienceLibrary(tmp_path)
    for key, lesson, confidence in [
        ("generic", "Review the draft for quality", "high"),
        ("repair-slide_plan", "Use one subtitle on the cover", "medium"),
    ]:
        library.record_experience("documents", key, cue="presentation", lesson=lesson,
                                  evidence="observed output", confidence=confidence)
    def top():
        return library.retrieve_guidance(domain="documents", query="presentation", limit=1)
    assert "Review the draft" in top()
    failed = {"tool": "slide_plan", "status": "failed"}
    saved = {"tool": "create_pptx_presentation", "status": "success"}
    library.track_outcomes("documents", [failed], "incomplete")
    library.track_outcomes("documents", [saved, failed], "completed")
    assert "one subtitle" in top()
    library.track_outcomes("documents", [failed, saved], "completed")
    row, = library.outcomes()
    assert (row["runs"], row["failures"], row["repairs"]) == (3, 3, 1)
