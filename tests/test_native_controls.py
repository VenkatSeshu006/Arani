from types import SimpleNamespace

import pytest

from tools.desktop_actions import connect, run, poll


def test_undo_does_not_overwrite_desktop_edits(tmp_path):
    desktop = tmp_path / "desk"
    desktop.mkdir()
    file = desktop / "notes.txt"
    file.write_text("old")
    def cmd(s):
        return run(s, tmp_path, desktop)
    assert "notes.txt" in cmd("/preview")
    cmd("/organize")
    dest = desktop / "Documents/notes.txt"
    assert dest.read_text() == "old"
    file.write_text("manual")
    with pytest.raises(ValueError, match="occupied"):
        cmd("/undo")
    file.unlink()
    dest.write_text("another edit")
    with pytest.raises(ValueError, match="changed"):
        cmd("/undo")
    dest.write_text("old")
    cmd("/undo")
    cmd("/copy notes.txt | second.txt")
    cmd("/move second.txt | draft.txt")
    cmd("/trash draft.txt")
    for _ in range(3):
        cmd("/undo")
    assert file.read_text() == "old"
    assert not (desktop / "second.txt").exists()
    with pytest.raises(ValueError):
        cmd("/move notes.txt | ../unsafe")


def test_events_and_monitor_dedup(tmp_path):
    run("/watch arani", tmp_path)
    run("/startup morning", tmp_path)
    run("/idle 3 rest", tmp_path)
    def search(text):
        assert text == "arani"
        return {"success": True, "results": [{"url": "https://example.org/#news", "title": "Release"}]}
    with connect(tmp_path) as db:
        notice = poll(db, True, 200, search)
        assert all(t in notice for t in ("morning", "rest", "Release"))
        db.execute("UPDATE rules SET due=0 WHERE kind='watch'")
        assert poll(db, False, 200, search) == ""
        assert poll(db, False, 2, search) == ""
        assert poll(db, False, 181, search) == "rest"
    run("/unwatch arani", tmp_path)
    assert "arani" not in run("/topics", tmp_path)


def test_catalog_selection():
    from tools.windows_catalog import matches
    apps = {"Code": {"c.exe"}, "Visual Studio Code": {"a.exe"}, "Firefox": {"b.exe"}}
    assert matches("code", apps)[0] == (100, "Code", "c.exe")
    assert matches("web browser", apps)[0][1] == "Firefox"
    assert matches("firefx", apps)[0][0] < 100


@pytest.mark.asyncio
async def test_steering_reaches_next_agent_turn(tmp_path, monkeypatch):
    from api import app
    from api.task_store import TaskStore
    from core.pi_runtime import PiAgentRuntime
    from tools.registry import ToolRegistry
    store = TaskStore()
    monkeypatch.setattr(app, "task_store", store)
    task = await store.create("Inspect notes")
    async def payload():
        return {"instruction": "focus on chapter seven"}
    request = SimpleNamespace(headers={}, json=payload)
    assert await app.steer_task(task, request) == {"queued": True}
    signal = store.get_cancel_event(task)
    calls = []
    class Model:
        def chat(self, **kwargs):
            calls.append(str(kwargs))
            return "Reviewed."
    registry = ToolRegistry()
    registry.register(name="read_file", description="Read", function=lambda: "")
    PiAgentRuntime(llm=Model(), arani_root=tmp_path, registry=registry,
                   cancel_event=signal).run("Inspect notes")
    assert any("chapter seven" in call for call in calls)
    assert list(signal.drain()) == []
    await store.request_cancel(task)
    with pytest.raises(app.HTTPException):
        await app.steer_task(task, request)


def test_tool_hints_and_model_metadata():
    from core.tool_relevance import preferred_tools
    from core.pi_runtime import is_large_model
    assert "find_workspace_files" in preferred_tools("查找文件")
    assert "manage_scheduled_task" in preferred_tools("Erinnere mich morgen")
    assert not is_large_model(SimpleNamespace(model_id="gpt-4", context_capacity=4096))



def test_workspace_copy_rename_undo(tmp_path):
    from tools.file_recipes import FileRecipes
    from tools.filesystem import AraniFilesystem
    recipes = FileRecipes(AraniFilesystem(str(tmp_path)))
    (tmp_path / "a.txt").write_text("original")
    recipes.copy_path("a.txt", "b.txt")
    recipes.move_path("b.txt", "c.txt")
    (tmp_path / "b.txt").write_text("manual")
    with pytest.raises(ValueError):
        recipes.checkpoints.rollback()
    (tmp_path / "b.txt").unlink()
    assert len(recipes.checkpoints.rollback(2)) == 2
    assert not (tmp_path / "c.txt").exists()
    assert not (tmp_path / "b.txt").exists()
    assert (tmp_path / "a.txt").read_text() == "original"


@pytest.mark.asyncio
async def test_native_reminder_only_claims_current_recipient(tmp_path, monkeypatch):
    from api import app
    from core.scheduler.models import ScheduledJob
    from core.scheduler.store import SchedulerStore
    monkeypatch.setattr(app, "ARANI_ROOT", tmp_path)
    store = SchedulerStore(tmp_path / "data/arani_scheduler.db")
    for task, target, kind in [("own", "native-1-1", "reminder"), ("other", "native-1-2", "reminder"),
                               ("never run", "native-1-1", "script")]:
        store.save_job(ScheduledJob(name=task, task=task, run_at="2020-01-01T00:00:00+00:00",
            metadata={"delivery_channel":"api", "delivery_target":target, "payload_type":kind}))
    request = SimpleNamespace(headers={})
    first = await app.native_notifications("native-1-1", request)
    assert len(first["notifications"]) == 1 and "own" in first["notifications"][0]
    assert not (await app.native_notifications("native-1-1", request))["notifications"]
    assert {job.task for job in store.list_jobs() if job.status == "pending"} == {"other", "never run"}


def test_setting_undo_respects_manual_changes(tmp_path, monkeypatch):
    from tools import desktop_actions
    settings = {"volume": "50"}
    def setting(kind, value=None):
        if value is not None:
            settings[kind] = value
        return settings[kind]
    monkeypatch.setattr(desktop_actions, "setting", setting)
    run("/volume 12", tmp_path, tmp_path)
    settings["volume"] = "40"
    with pytest.raises(ValueError):
        run("/undo", tmp_path, tmp_path)
    settings["volume"] = "12"
    run("/undo", tmp_path, tmp_path)
    assert settings["volume"] == "50"


def test_native_workspace_rollback_requires_explicit_target(tmp_path):
    from tools.file_recipes import FileRecipes
    from tools.filesystem import AraniFilesystem
    workspace = tmp_path / "workspace/projects"
    recipes = FileRecipes(AraniFilesystem(str(workspace)))
    (workspace / "source.txt").write_text("review")
    recipes.copy_path("source.txt", "dest.txt")
    assert "dest.txt" in run("/history", tmp_path)
    with pytest.raises(ValueError):
        run("/rollback ../outside.txt", tmp_path)
    with pytest.raises(ValueError):
        run("/rollback", tmp_path)
    assert "Reversed" in run("/rollback dest.txt", tmp_path)
    assert not (workspace / "dest.txt").exists()
    assert (workspace / "source.txt").read_text() == "review"


def test_model_selection_preserves_other_settings(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text('model:\n  chat_model: "old"\n  task_model: "untouched"\n# comment\n')
    run("/model chat new:1", tmp_path)
    assert "chat: new:1" in run("/models", tmp_path)
    assert 'task_model: "untouched"\n# comment' in cfg.read_text()
    with pytest.raises(ValueError):
        run("/model chat wrong\\nname", tmp_path)


def test_model_context_and_tools_metadata():
    from core.llm import AraniLLM
    llm = object.__new__(AraniLLM)
    llm.base_url = "http://localhost/test-native"
    llm.model_id = "model-one"
    entry = SimpleNamespace(id=llm.model_id, context_length=4096, capabilities={"tools":False})
    llm.client = SimpleNamespace(models=SimpleNamespace(list=lambda: SimpleNamespace(data=[entry])))
    try:
        assert llm.list_available_models() == ["model-one"]
        assert llm.context_capacity == 4096
        assert llm._model_tools[llm.base_url, llm.model_id] is False
    finally:
        AraniLLM.clear_cache()


def test_provider_panel_preserves_disabled_cloud_and_other_settings(tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text('model:\n  cloud:\n    enabled: false\n    provider: "auto"  # preference\n    task_only: true\n')
    run("/model provider groq", tmp_path)
    assert "provider: groq" in run("/providers", tmp_path)
    before = cfg.read_bytes()
    assert b"enabled: false" in before and b"task_only: true" in before
    assert b"# preference" in before
    with pytest.raises(ValueError):
        run("/model provider unknown", tmp_path)
    assert cfg.read_bytes() == before


def test_routine_panel_mutations_are_scoped_to_selection(tmp_path):
    import json
    from core.scheduler.models import ScheduledJob
    from core.scheduler.store import SchedulerStore
    store = SchedulerStore(tmp_path / "data/arani_scheduler.db")
    job = ScheduledJob(name="Daily", task="read", run_at="2035-01-01T00:00:00+00:00")
    store.save_job(job)
    run("/idle 10 stretch", tmp_path)
    rules = json.loads(run("/routine-panel", tmp_path))
    assert rules[0]["minutes"] == 10 and rules[1]["id"] == job.job_id
    for op, status in [("pause", "paused"), ("resume", "pending"), ("cancel", "cancelled")]:
        assert run(f"/{op} {job.job_id}", tmp_path) == status
    assert json.loads(run("/routine-panel", tmp_path)) == rules[:1]
    run(f"/forget {rules[0]['local']}", tmp_path)
    assert json.loads(run("/routine-panel", tmp_path)) == []
