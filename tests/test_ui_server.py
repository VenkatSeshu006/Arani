"""Tests for Arani UI server real-service endpoints and session persistence."""

from datetime import datetime, timedelta, timezone
import threading
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from core.contracts import TaskArtifact, TaskContract, TaskEvent
import ui.server as ui_server
from core.scheduler.models import ScheduledJob
from core.scheduler.runtime import create_scheduler
from ui.session_store import UISessionStore


@pytest.mark.asyncio
async def test_tool_catalogs_use_execution_config(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("security: {allow_network: true}")
    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    seen = []

    def registry(**kwargs):
        seen.append(kwargs["config"]["security"]["allow_network"])
        return SimpleNamespace(list_tools=lambda: [])

    monkeypatch.setattr(ui_server, "build_registry", registry)
    monkeypatch.setattr(ui_server, "get_agents", lambda: [])
    await ui_server.tools(None)
    await ui_server.capabilities(None)
    assert seen == [True, True]


def test_gpu_telemetry_reports_unavailable_or_valid_nvidia_devices(monkeypatch):
    import ui.telemetry as telemetry

    monkeypatch.setattr(telemetry.shutil, "which", lambda _name: None)
    unavailable = telemetry.read_gpu_stats()
    assert unavailable["status"] == "unavailable"
    assert unavailable["devices"] == []
    assert unavailable["reason"]
    telemetry.read_gpu_process_stats.cache_clear()
    assert telemetry.read_gpu_process_stats()["status"] == "unavailable"

    monkeypatch.setattr(telemetry.shutil, "which", lambda _name: "nvidia-smi")

    def fake_nvidia_smi(arguments, **_kwargs):
        if "--query-compute-apps=pid,process_name,used_memory" in arguments:
            return SimpleNamespace(
                returncode=0,
                stdout="42, FoundryLocal.exe, 1024\n",
                stderr="",
            )
        return SimpleNamespace(
            returncode=0,
            stdout="NVIDIA GeForce RTX, 35, 2048, 8192\n",
            stderr="",
        )

    monkeypatch.setattr(
        telemetry.subprocess,
        "run",
        fake_nvidia_smi,
    )
    telemetry.read_gpu_stats.cache_clear()
    telemetry.read_gpu_process_stats.cache_clear()
    available = telemetry.read_gpu_stats()
    assert available == {
        "status": "available",
        "provider": "nvidia-smi",
        "devices": [{
            "name": "NVIDIA GeForce RTX",
            "utilization_percent": 35.0,
            "memory_used_mb": 2048.0,
            "memory_total_mb": 8192.0,
        }],
        "reason": None,
    }
    assert telemetry.read_gpu_process_stats() == {
        "status": "available",
        "provider": "nvidia-smi",
        "processes": [{
            "pid": 42,
            "name": "FoundryLocal.exe",
            "memory_used_mb": 1024.0,
        }],
        "truncated": False,
    }
    monkeypatch.setattr(
        telemetry.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=0,
            stdout="invalid process row\n",
            stderr="",
        ),
    )
    telemetry.read_gpu_process_stats.cache_clear()
    assert telemetry.read_gpu_process_stats()["status"] == "unavailable"


def test_process_telemetry_is_bounded_and_reports_active_task_count(monkeypatch, tmp_path):
    import ui.telemetry as telemetry

    monkeypatch.setattr(telemetry, "read_cpu_percent", lambda: 10.0)
    monkeypatch.setattr(telemetry, "read_gpu_stats", lambda: {"status": "unavailable"})
    monkeypatch.setattr(
        telemetry,
        "read_gpu_process_stats",
        lambda: {"status": "unavailable", "processes": [], "truncated": False},
    )
    monkeypatch.setattr(telemetry, "read_memory_stats", lambda: {"percent": 20.0})
    monkeypatch.setattr(
        telemetry,
        "read_process_stats",
        lambda: {
            "status": "available",
            "pid": 10,
            "working_set_mb": 64.0,
            "private_mb": 40.0,
        },
    )
    monkeypatch.setattr(telemetry, "read_disk_stats", lambda _path: {"percent": 30.0})
    monkeypatch.setattr(telemetry, "ping_endpoint_ms", lambda _endpoint: None)
    monkeypatch.setattr(telemetry, "workspace_stats", lambda _workspace: {"files": 0})

    result = telemetry.collect_telemetry(
        tmp_path,
        tmp_path,
        "http://127.0.0.1:64733/v1",
        active_tasks=3,
    )

    assert result["process"]["working_set_mb"] == 64.0
    assert result["active_tasks"] == 3


def test_current_process_memory_telemetry_is_explicit():
    import ui.telemetry as telemetry

    process = telemetry.read_process_stats()

    assert process["status"] in {"available", "unavailable"}
    assert process["pid"] > 0
    if process["status"] == "available":
        assert process["working_set_mb"] > 0
        assert process["private_mb"] > 0
    else:
        assert process["working_set_mb"] is None
        assert process["private_mb"] is None


def test_ui_session_store_roundtrip_and_recovery(tmp_path):
    store = UISessionStore(tmp_path / "sessions.db")
    now = datetime.now(timezone.utc).isoformat()
    store.save({
        "id": "s1",
        "prompt": "Check workspace",
        "title": "Check workspace",
        "mode": "auto",
        "status": "running",
        "created_at": now,
        "updated_at": now,
        "active_agent": "DeveloperAgent",
        "context_file": "README.md",
        "plan": {"task_title": "Plan", "steps": []},
        "assignments": [],
        "events": [],
        "messages": [{"id": "m1", "role": "user", "content": "Check workspace", "at": now}],
        "result": None,
        "error": None,
    })

    items = store.list_recent()
    assert len(items) == 1
    assert items[0]["status"] == "interrupted"
    assert "interrupted" in items[0]["error"].lower()
    events = store.list_events("s1")
    assert len(events) == 1
    assert events[0]["type"] == "task_interrupted"
    assert events[0]["payload"]["reason"] == items[0]["error"]
    checkpoints = store.list_checkpoints("s1")
    assert len(checkpoints) == 1
    assert checkpoints[0].phase == "recovery"
    assert checkpoints[0].status.value == "interrupted"
    assert checkpoints[0].event_sequence == events[0]["sequence"]
    assert store.list_recent()[0]["status"] == "interrupted"
    assert len(store.list_events("s1")) == 1
    assert store.delete("s1") is True
    assert store.get("s1") is None


def test_task_events_are_typed_durable_and_replayable(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "result.txt").write_text("completed artifact", encoding="utf-8")
    monkeypatch.setattr(ui_server, "WORKSPACE_ROOT", workspace)
    now = datetime.now(timezone.utc).isoformat()
    session = {
        "id": "task-1",
        "prompt": "Inspect the workspace",
        "title": "Inspect the workspace",
        "mode": "agent",
        "status": "running",
        "created_at": now,
        "updated_at": now,
        "active_agent": None,
        "context_file": None,
        "plan": None,
        "assignments": [],
        "events": [],
        "messages": [],
        "result": None,
        "error": None,
    }
    store = UISessionStore(tmp_path / "sessions.db")
    store.save(session)
    monkeypatch.setattr(ui_server.dashboard, "store", store)
    monkeypatch.setattr(ui_server.dashboard, "tasks", {"task-1": session})

    ui_server.dashboard.emit("task-1", {"type": "task_started", "task": "Inspect"})
    ui_server.dashboard.emit(
        "task-1",
        {
            "type": "tool_finished",
            "tool": "create_html_report",
            "status": "completed",
            "artifact_path": "result.txt",
        },
    )

    reopened = UISessionStore(tmp_path / "sessions.db")
    artifacts = reopened.list_artifacts(task_id="task-1")
    assert len(artifacts) == 1
    assert artifacts[0].path == "result.txt"
    first_page = reopened.list_events("task-1", limit=1)
    checkpoints = reopened.list_checkpoints("task-1")
    assert [item.phase for item in checkpoints] == ["task_started", "tool_finished"]
    assert checkpoints[-1].event_sequence == reopened.list_events("task-1")[-1]["sequence"]
    assert len(first_page) == 1
    assert first_page[0]["type"] == "task_started"
    assert first_page[0]["task_id"] == "task-1"
    assert first_page[0]["session_id"] == "task-1"
    assert first_page[0]["source"] == "arani.ui"
    assert first_page[0]["payload"] == {"task": "Inspect"}
    assert TaskEvent.model_validate({
        field: first_page[0][field]
        for field in TaskEvent.model_fields
    })

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        state = client.get("/api/tasks/task-1")
        assert state.status_code == 200
        assert state.json()["status"] == "running"

        replay = client.get(
            f"/api/tasks/task-1/events?after={first_page[0]['sequence']}&limit=1"
        )
        assert replay.status_code == 200
        assert [event["type"] for event in replay.json()["events"]] == ["tool_finished"]
        assert replay.json()["next_cursor"] > first_page[0]["sequence"]

        checkpoint_response = client.get("/api/tasks/task-1/checkpoints?limit=1")
        assert checkpoint_response.status_code == 200
        assert checkpoint_response.json()["checkpoints"][0]["phase"] == "task_started"
        assert checkpoint_response.json()["automatic_replay"] is False
        invalid_checkpoints = client.get("/api/tasks/task-1/checkpoints?limit=0")
        assert invalid_checkpoints.status_code == 400

        invalid_cursor = client.get("/api/tasks/task-1/events?after=-1")
        assert invalid_cursor.status_code == 400
        missing = client.get("/api/tasks/missing/events")
        assert missing.status_code == 404

    assert reopened.delete("task-1")
    assert reopened.list_events("task-1") == []
    assert reopened.list_checkpoints("task-1") == []
    assert reopened.list_artifacts(task_id="task-1") == []


def test_artifact_download_is_workspace_scoped(monkeypatch, tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "result.txt").write_text("local artifact", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("not in workspace", encoding="utf-8")

    store = UISessionStore(tmp_path / "sessions.db")
    now = datetime.now(timezone.utc).isoformat()
    store.save({
        "id": "artifact-task",
        "prompt": "Create a report",
        "status": "completed",
        "created_at": now,
        "updated_at": now,
    })
    valid = store.register_artifact(
        TaskArtifact(task_id="artifact-task", path="result.txt", tool="create_html_report")
    )
    escaped = store.register_artifact(
        TaskArtifact(task_id="artifact-task", path="../outside.txt", tool="create_html_report")
    )
    monkeypatch.setattr(ui_server.dashboard, "store", store)
    monkeypatch.setattr(ui_server, "WORKSPACE_ROOT", workspace)

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        listed = client.get("/api/artifacts?task_id=artifact-task")
        assert listed.status_code == 200
        assert [item["artifact_id"] for item in listed.json()["artifacts"]] == [
            valid.artifact_id,
        ]

        downloaded = client.get(f"/api/artifacts/{valid.artifact_id}")
        assert downloaded.status_code == 200
        assert downloaded.text == "local artifact"
        assert downloaded.headers["content-disposition"].startswith("attachment;")

        forbidden = client.get(f"/api/artifacts/{escaped.artifact_id}")
        assert forbidden.status_code == 403
        missing = client.get("/api/artifacts/unknown")
        assert missing.status_code == 404


def test_ui_session_store_rejects_invalid_task_contract(tmp_path):
    store = UISessionStore(tmp_path / "sessions.db")
    now = datetime.now(timezone.utc).isoformat()
    session = {
        "id": "invalid-task",
        "prompt": "Do work",
        "status": "made_up",
        "created_at": now,
        "updated_at": now,
    }

    with pytest.raises(ValueError) as exc_info:
        store.save(session)
    assert "status" in str(exc_info.value)

    task = TaskContract(
        id="task-2",
        objective="Do work",
        status="queued",
        created_at=now,
        updated_at=now,
    )
    assert task.status.value == "queued"


def test_conversation_keeps_separate_task_ids_and_scoped_history(monkeypatch, tmp_path):
    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    dashboard = ui_server.Dashboard()
    dashboard.pool.shutdown(wait=True)
    dashboard.pool = SimpleNamespace(submit=lambda fn, *args: fn(*args))
    prompts = []
    monkeypatch.setattr(ui_server, "AraniLLM", lambda: SimpleNamespace(
        generate=lambda **kwargs: prompts.append(kwargs["prompt"]) or "answer"))
    first = dashboard.submit("My topic is astronomy", "chat", conversation_id="one")
    dashboard.submit("My topic is music", "chat", conversation_id="two")
    second = dashboard.submit("What was my topic?", "chat", conversation_id="one")
    assert first != second
    assert "astronomy" not in prompts[1]
    assert "astronomy" in prompts[2] and "music" not in prompts[2]


def test_task_submission_idempotency_is_persistent_and_rejects_key_reuse(monkeypatch, tmp_path):
    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    dashboard = ui_server.Dashboard()
    dashboard.pool.shutdown(wait=True)
    submitted = []

    class IdlePool:
        def submit(self, *args, **kwargs):
            submitted.append((args, kwargs))

    dashboard.pool = IdlePool()
    key = "request-123"
    first_id, created = dashboard.submit_idempotent(
        "Inspect workspace",
        idempotency_key=key,
        request_hash="hash-a",
    )
    replay_id, replay_created = dashboard.submit_idempotent(
        "Inspect workspace",
        idempotency_key=key,
        request_hash="hash-a",
    )

    assert first_id == replay_id
    assert created is True
    assert replay_created is False
    assert len(submitted) == 1

    with pytest.raises(ValueError, match="different request"):
        dashboard.submit_idempotent(
            "Change workspace",
            idempotency_key=key,
            request_hash="hash-b",
        )

    reopened = UISessionStore(tmp_path / "data" / "arani_ui_sessions.db")
    assert reopened.get(first_id)["status"] == "queued"


def test_approval_decisions_are_audited_without_persisting_details(monkeypatch, tmp_path):
    store = UISessionStore(tmp_path / "sessions.db")
    broker = ui_server.ApprovalBroker(store=store)
    monkeypatch.setattr(ui_server.dashboard, "store", store)
    monkeypatch.setattr(ui_server, "approval_broker", broker)
    result = []
    request_started = threading.Event()

    def request_approval():
        request_started.set()
        result.append(broker.request(
            "mcp_tool",
            {"server": "sample", "tool": "write", "arguments": {"secret": "not stored"}},
        ))

    thread = threading.Thread(target=request_approval)
    thread.start()
    assert request_started.wait(timeout=1)
    pending = None
    for _ in range(100):
        requests = broker.list()
        if requests:
            pending = requests[0]
            break
        threading.Event().wait(0.01)
    assert pending is not None
    assert pending["details"]["arguments"]["secret"] == "not stored"
    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        pending_response = client.get("/api/approvals")
        assert pending_response.status_code == 200
        assert pending_response.json()["approvals"][0]["id"] == pending["id"]
        approval_response = client.post(
            f"/api/approvals/{pending['id']}/resolve",
            json={"approved": True},
        )
        assert approval_response.status_code == 200
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert result == [True]

    history = store.list_approval_history()
    assert len(history) == 1
    assert history[0]["approval_id"] == pending["id"]
    assert history[0]["kind"] == "mcp_tool"
    assert history[0]["status"] == "approved"
    assert "secret" not in str(history[0])

    store.record_approval_request("orphan-approval", "arani_upgrade", datetime.now(timezone.utc).isoformat())
    recovered_broker = ui_server.ApprovalBroker(store=store)
    assert recovered_broker.resolve("orphan-approval", approved=True) is False
    recovered = {item["approval_id"]: item for item in store.list_approval_history()}
    assert recovered["orphan-approval"]["status"] == "interrupted"
    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        history_response = client.get("/api/approvals/history?limit=2")
        assert history_response.status_code == 200
        assert len(history_response.json()["approvals"]) == 2


def test_cancelled_ui_task_cannot_be_reported_as_completed(monkeypatch, tmp_path):
    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    dashboard = ui_server.Dashboard()
    dashboard.pool.shutdown(wait=True)
    now = datetime.now(timezone.utc).isoformat()
    task = {
        "id": "cancel-task",
        "prompt": "Run a task",
        "title": "Run a task",
        "mode": "chat",
        "status": "queued",
        "created_at": now,
        "updated_at": now,
        "active_agent": None,
        "context_file": None,
        "plan": None,
        "assignments": [],
        "events": [],
        "messages": [],
        "result": None,
        "error": None,
    }
    dashboard.tasks[task["id"]] = task
    dashboard.store.save(task)
    started = threading.Event()

    def complete_after_cancel(_task_id, _prompt, _history, _intent, _context_note):
        started.set()
        assert dashboard._cancel_events[task["id"]].wait(timeout=10)
        return {
            "agent": "Fake",
            "status": "completed",
            "answer": "A late completion",
        }

    monkeypatch.setattr(dashboard, "_run_conversational", complete_after_cancel)
    worker = threading.Thread(
        target=dashboard.run_task,
        args=(task["id"], task["prompt"], "chat", None),
    )
    worker.start()
    assert started.wait(timeout=10)
    assert dashboard.cancel_task(task["id"])
    worker.join(timeout=10)
    assert not worker.is_alive()
    assert dashboard.tasks[task["id"]]["status"] == "cancelled"
    assert dashboard.tasks[task["id"]]["result"]["status"] == "cancelled"
    assert "not been reported as completed" in dashboard.tasks[task["id"]]["messages"][-1]["content"]
    assert dashboard.cancel_task(task["id"]) is False


def test_queued_cancelled_task_does_not_start(monkeypatch, tmp_path):
    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    dashboard = ui_server.Dashboard()
    dashboard.pool.shutdown(wait=True)
    now = datetime.now(timezone.utc).isoformat()
    task = {
        "id": "queued-cancel-task",
        "prompt": "Do not start",
        "title": "Do not start",
        "mode": "chat",
        "status": "queued",
        "created_at": now,
        "updated_at": now,
        "active_agent": None,
        "context_file": None,
        "plan": None,
        "assignments": [],
        "events": [],
        "messages": [],
        "result": None,
        "error": None,
    }
    dashboard.tasks[task["id"]] = task
    dashboard.store.save(task)
    assert dashboard.cancel_task(task["id"])
    monkeypatch.setattr(
        dashboard,
        "_run_conversational",
        lambda *_args: pytest.fail("A cancelled queued task must not start."),
    )

    dashboard.run_task(task["id"], task["prompt"], "chat", None)
    assert dashboard.tasks[task["id"]]["status"] == "cancelled"
    assert dashboard.tasks[task["id"]]["events"][-1]["type"] == "task_cancelled"


def test_reusing_ui_session_clears_previous_task_result_and_pipeline(monkeypatch, tmp_path):
    from datetime import datetime, timezone

    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    dashboard = ui_server.Dashboard()
    dashboard.pool.shutdown(wait=True)

    class IdlePool:
        def submit(self, *_args, **_kwargs):
            return None

    dashboard.pool = IdlePool()
    now = datetime.now(timezone.utc).isoformat()
    previous = {
        "id": "session-1",
        "prompt": "Old task",
        "title": "Old task",
        "mode": "auto",
        "status": "completed",
        "created_at": now,
        "updated_at": now,
        "active_agent": "AraniAgent",
        "active_tool": "run_pytest",
        "context_file": None,
        "plan": {"task_title": "Old plan"},
        "assignments": [{"agent": "OldAgent"}],
        "events": [{"type": "task_completed"}],
        "messages": [{"id": "old", "role": "assistant", "content": "All tests passed."}],
        "result": {"answer": "All tests passed."},
        "error": None,
    }
    dashboard.tasks[previous["id"]] = previous
    dashboard.store.save(previous)

    task_id = dashboard.submit("Build a new feature", mode="agent", session_id="session-1")

    assert task_id == "session-1"
    assert previous["status"] == "queued"
    assert previous["title"] == "Build a new feature"
    assert previous["active_agent"] is None
    assert previous["active_tool"] is None
    assert previous["plan"] is None
    assert previous["assignments"] == []
    assert previous["events"] == []
    assert previous["result"] is None
    assert previous["error"] is None
    assert len(previous["messages"]) == 2
    assert dashboard.store.get("session-1")["result"] is None


def test_scheduler_runtime_supports_data_analysis_capability():
    worker = create_scheduler()
    agents = worker.engine.executor.registry.get_by_capability("data_analysis")
    assert len(agents) == 1
    assert agents[0].name == "AraniCodingAgent"


def test_ui_server_real_endpoints(monkeypatch, tmp_path):
    task_store = UISessionStore(tmp_path / "ui-sessions.db")
    now = datetime.now(timezone.utc).isoformat()
    task_store.save({
        "id": "api-session-1",
        "prompt": "Inspect the API",
        "title": "Inspect the API",
        "mode": "agent",
        "status": "completed",
        "created_at": now,
        "updated_at": now,
        "active_agent": None,
        "context_file": None,
        "plan": None,
        "assignments": [],
        "events": [],
        "messages": [],
        "result": {"answer": "Inspected"},
        "error": None,
    })
    monkeypatch.setattr(ui_server.dashboard, "store", task_store)
    monkeypatch.setattr(ui_server.dashboard, "tasks", {})
    monkeypatch.setattr(
        ui_server,
        "_local_model_status",
        lambda: {
            "state": "ready",
            "endpoint": "http://127.0.0.1:51127/v1",
            "model": "qwen2.5-coder-3b-instruct-generic-gpu:2",
            "available_models": ["qwen2.5-coder-3b-instruct-generic-gpu:2"],
            "network_enabled": False,
        },
    )
    import ui.telemetry as ui_telemetry
    monkeypatch.setattr(ui_telemetry, "ping_endpoint_ms", lambda _ep: 4.2)

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        dash = client.get("/api/dashboard")
        assert dash.status_code == 200
        payload = dash.json()
        assert payload["model"]["state"] == "ready"
        assert "git" in payload
        assert "telemetry" in payload
        assert "services" in payload
        assert len(payload["agents"]) >= 5

        tasks = client.get("/api/tasks?limit=5&offset=0")
        assert tasks.status_code == 200
        assert tasks.json()["limit"] == 5
        assert [item["id"] for item in tasks.json()["tasks"]] == ["api-session-1"]
        completed = client.get("/api/tasks?status=completed")
        assert [item["id"] for item in completed.json()["tasks"]] == ["api-session-1"]

        sessions = client.get("/api/sessions?limit=5")
        assert sessions.status_code == 200
        assert [item["id"] for item in sessions.json()["sessions"]] == ["api-session-1"]
        session = client.get("/api/sessions/api-session-1")
        assert session.status_code == 200
        assert session.json()["prompt"] == "Inspect the API"

        bad_tasks = client.get("/api/tasks?status=unknown")
        assert bad_tasks.status_code == 400
        bad_limit = client.get("/api/sessions?limit=0")
        assert bad_limit.status_code == 400

        agents = client.get("/api/agents")
        assert agents.status_code == 200
        assert len(agents.json()["agents"]) >= 5

        tools = client.get("/api/tools")
        assert tools.status_code == 200
        assert len(tools.json()["tools"]) > 10

        submitted = []

        class IdlePool:
            def submit(self, *args, **kwargs):
                submitted.append((args, kwargs))

            def shutdown(self, **kwargs):
                return None

        monkeypatch.setattr(ui_server.dashboard, "pool", IdlePool())
        first = client.post(
            "/api/tasks",
            json={"prompt": "Run an idempotent task", "mode": "agent"},
            headers={
                "Origin": "http://127.0.0.1:8765",
                "Idempotency-Key": "api-request-1",
            },
        )
        replay = client.post(
            "/api/tasks",
            json={"prompt": "Run an idempotent task", "mode": "agent"},
            headers={
                "Origin": "http://127.0.0.1:8765",
                "Idempotency-Key": "api-request-1",
            },
        )
        conflict = client.post(
            "/api/tasks",
            json={"prompt": "A different task", "mode": "agent"},
            headers={
                "Origin": "http://127.0.0.1:8765",
                "Idempotency-Key": "api-request-1",
            },
        )
        assert first.status_code == 202
        assert replay.status_code == 200
        assert replay.json()["replayed"] is True
        assert replay.json()["id"] == first.json()["id"]
        assert conflict.status_code == 409
        assert len(submitted) == 1

        tele = client.get("/api/telemetry")
        assert tele.status_code == 200
        assert "memory" in tele.json()["telemetry"]
        assert "workspace" in tele.json()["telemetry"]
        assert tele.json()["telemetry"]["process"]["pid"] > 0
        assert tele.json()["telemetry"]["active_tasks"] >= 1
        assert tele.json()["telemetry"]["gpu_processes"]["status"] in {
            "available",
            "unavailable",
        }
        assert tele.json()["telemetry"]["gpu"]["status"] in {"available", "unavailable"}

        tree = client.get("/api/workspace/tree?scope=repo")
        assert tree.status_code == 200
        assert any(item["name"] == "arani.py" for item in tree.json()["entries"])

        file_res = client.get("/api/workspace/file?scope=repo&path=pyproject.toml")
        assert file_res.status_code == 200
        assert "starlette" in file_res.json()["content"]

        bad_file = client.get("/api/workspace/file?scope=repo&path=../../Windows/System32/drivers/etc/hosts")
        assert bad_file.status_code == 400

        caps = client.get("/api/capabilities")
        assert caps.status_code == 200
        assert len(caps.json()["tools"]) > 10

        search_res = client.get("/api/workspace/search?scope=repo&q=AraniRouter")
        assert search_res.status_code == 200
        assert len(search_res.json()["matches"]) >= 1

        diff_res = client.get("/api/git/diff?path=OPERATIONS.md")
        assert diff_res.status_code == 200
        assert diff_res.json()["path"] == "OPERATIONS.md"
        assert isinstance(diff_res.json()["history"], list)


def test_ui_schedule_retry_and_origin_guard(monkeypatch, tmp_path):
    from core.scheduler.engine import SchedulerEngine
    from core.scheduler.store import SchedulerStore

    store = SchedulerStore(tmp_path / "sched.db")
    future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    job = ScheduledJob(
        name="Failed test job",
        task="Analyze CSV",
        schedule_type="once",
        run_at=future,
        status="failed",
        last_error="boom",
        metadata={"action": "analyze_data"},
    )
    store.save_job(job)
    monkeypatch.setattr(ui_server, "_schedule_engine", lambda: SchedulerEngine(store, executor=lambda j: None))

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        blocked = client.post(
            f"/api/schedule/{job.job_id}/retry",
            headers={"Origin": "https://evil.example"},
        )
        assert blocked.status_code == 403

        retried = client.post(
            f"/api/schedule/{job.job_id}/retry",
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert retried.status_code == 200
        assert retried.json()["job"]["status"] == "pending"

        cleared = client.post(
            "/api/terminal/clear",
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert cleared.status_code == 200
        assert cleared.json()["cleared"] is True


def test_ui_workspace_create_containment(monkeypatch, tmp_path):
    monkeypatch.setattr(ui_server, "WORKSPACE_ROOT", tmp_path)

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        ok = client.post(
            "/api/workspace/create",
            json={"path": "demo/hello.txt", "kind": "file", "content": "hi"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert ok.status_code == 201
        assert (tmp_path / "demo" / "hello.txt").read_text(encoding="utf-8") == "hi"

        escape = client.post(
            "/api/workspace/create",
            json={"path": "../../evil.txt", "kind": "file", "content": "nope"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert escape.status_code in {400, 403}

        saved = client.post(
            "/api/workspace/save",
            json={"path": "demo/hello.txt", "content": "updated content"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert saved.status_code == 200
        assert (tmp_path / "demo" / "hello.txt").read_text(encoding="utf-8") == "updated content"

        (tmp_path / "demo" / "chart.svg").write_text("<svg/>", encoding="utf-8")
        raw = client.get("/api/workspace/raw?path=demo/chart.svg")
        assert raw.status_code == 200
        assert "image/svg+xml" in raw.headers["content-type"]


def test_ui_integration_plan_per_feature_approval_gate(monkeypatch, tmp_path):
    from core.feature_integration import FeatureIntegrationStore

    store = FeatureIntegrationStore(tmp_path / "integ.db")
    monkeypatch.setattr(ui_server, "_integration_store", lambda: store)
    monkeypatch.setattr(ui_server, "WORKSPACE_ROOT", tmp_path)

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        created = client.post(
            "/api/integrations/plan",
            json={
                "source_ref": "oss-sample",
                "goal": "Port helper",
                "features": [{"name": "Helper X", "description": "Add helper X"}],
            },
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert created.status_code == 201
        plan = created.json()["plan"]
        feat_id = plan["features"][0]["feature_id"]

        # Implementation must be blocked until this specific feature is approved.
        blocked = client.post(
            f"/api/integrations/{plan['plan_id']}/features/{feat_id}/implement",
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert blocked.status_code == 409

        decided = client.post(
            f"/api/integrations/{plan['plan_id']}/features/{feat_id}/decide",
            json={"approved": True, "note": "Approved"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert decided.status_code == 200
        assert decided.json()["feature"]["status"] == "approved"

        listed = client.get("/api/integrations")
        assert listed.status_code == 200
        assert len(listed.json()["plans"]) == 1


def test_ui_arani_codex_playbook_endpoints(monkeypatch, tmp_path):
    from memory.arani_profile import AraniProfileStore
    from ui.session_store import UISessionStore

    monkeypatch.setattr(ui_server, "ROOT", tmp_path)
    monkeypatch.setattr(ui_server, "WORKSPACE_ROOT", tmp_path / "ws")
    (tmp_path / "ws").mkdir()
    (tmp_path / "config.yaml").write_text("security:\n  allow_network: false\nexecution:\n  pytest_enabled: true\n", encoding="utf-8")

    # Save a session directly in dashboard store to test promote & FTS5 recall
    store = UISessionStore(tmp_path / "sessions.db")
    monkeypatch.setattr(ui_server.dashboard, "store", store)
    monkeypatch.setitem(
        ui_server.dashboard.tasks,
        "sess-arani-1",
        {
            "id": "sess-arani-1",
            "prompt": "Generate SVG latency chart",
            "title": "Generate SVG latency chart",
            "mode": "agent",
            "status": "completed",
            "created_at": "2026-11-25T10:00:00+00:00",
            "updated_at": "2026-11-25T10:00:10+00:00",
            "active_agent": None,
            "context_file": None,
            "plan": None,
            "assignments": [],
            "events": [],
            "messages": [{"id": "m1", "role": "assistant", "content": "Built chart.svg safely.", "at": "2026-11-25T10:00:10+00:00"}],
            "result": {"answer": "Built chart.svg safely."},
            "error": None,
        },
    )
    store.save(ui_server.dashboard.tasks["sess-arani-1"])

    assert AraniProfileStore

    with TestClient(ui_server.app, base_url="http://127.0.0.1:8765") as client:
        prof = client.get("/api/codex")
        assert prof.status_code == 200
        assert "user" in prof.json()["codex"]

        upd = client.post(
            "/api/codex",
            json={"kind": "user", "content": "# Arani User\n- Prefers concise Arani output\n"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert upd.status_code == 200
        assert "Arani output" in client.get("/api/codex").json()["codex"]["user"]

        sk = client.post(
            "/api/playbooks/from-session",
            json={"session_id": "sess-arani-1", "name": "chart-builder"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert sk.status_code == 201
        assert any(s["name"] == "chart-builder" for s in client.get("/api/playbooks").json()["playbooks"])

        cron = client.post(
            "/api/schedule/natural",
            json={"expression": "every 15 minutes", "task": "Check local workspace telemetry"},
            headers={"Origin": "http://127.0.0.1:8765"},
        )
        assert cron.status_code == 201
        assert cron.json()["parsed"]["interval_seconds"] == 900

        recall = client.get("/api/recall?q=latency")
        assert recall.status_code == 200
        assert any(s["id"] == "sess-arani-1" for s in recall.json()["sessions"])
