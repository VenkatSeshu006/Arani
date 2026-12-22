"""Integration tests for Arani API."""
import pytest
import asyncio
import api.app as api_app
from datetime import datetime
from types import SimpleNamespace
from fastapi.testclient import TestClient
from api.app import api_approval_broker, app
from api.task_store import TaskStore
from core.gateway import AraniGatewayHub
from core.router import AraniRouter


@pytest.fixture
def client(monkeypatch):
    """FastAPI test client."""
    monkeypatch.setattr(api_app, "task_store", TaskStore())
    return TestClient(app)


@pytest.fixture
def fresh_store():
    """Fresh task store for each test."""
    store = TaskStore()
    return store


@pytest.mark.asyncio
async def test_task_store_create():
    """Test creating a task."""
    store = TaskStore()
    task_id = await store.create("test prompt")
    assert task_id is not None
    
    task = await store.get(task_id)
    assert task is not None
    assert task.prompt == "test prompt"
    assert task.status == "queued"


@pytest.mark.asyncio
async def test_task_store_update_status():
    """Test updating task status."""
    store = TaskStore()
    task_id = await store.create("test")
    
    result = await store.update_status(task_id, "running")
    assert result is True
    
    task = await store.get(task_id)
    assert task.status == "running"


@pytest.mark.asyncio
async def test_task_store_messages():
    """Test adding messages to task."""
    store = TaskStore()
    task_id = await store.create("test")
    
    result = await store.add_message(task_id, "user", "hello")
    assert result is True
    
    task = await store.get(task_id)
    assert len(task.messages) == 1
    assert task.messages[0].role == "user"
    assert task.messages[0].content == "hello"


@pytest.mark.asyncio
async def test_task_store_events():
    """Test publishing events."""
    store = TaskStore()
    task_id = await store.create("test")
    
    result = await store.add_event(task_id, "task_started", {"data": "test"})
    assert result is True
    
    task = await store.get(task_id)
    assert len(task.events) == 1
    assert task.events[0].type == "task_started"


@pytest.mark.asyncio
async def test_task_store_set_result():
    """Test marking task complete."""
    store = TaskStore()
    task_id = await store.create("test")
    
    result = await store.set_result(task_id, {"output": "result"})
    assert result is True
    
    task = await store.get(task_id)
    assert task.status == "completed"
    assert task.result == {"output": "result"}


@pytest.mark.asyncio
async def test_task_store_set_error():
    """Test marking task failed."""
    store = TaskStore()
    task_id = await store.create("test")
    
    result = await store.set_result(task_id, None, error="Something went wrong")
    assert result is True
    
    task = await store.get(task_id)
    assert task.status == "failed"
    assert task.error == "Something went wrong"


@pytest.mark.asyncio
async def test_task_store_preserves_non_success_final_status():
    store = TaskStore()
    task_id = await store.create("Build and verify a project")

    result = await store.set_result(
        task_id,
        {"status": "needs_review"},
        status="needs_review",
    )

    task = await store.get(task_id)
    assert result is True
    assert task.status == "needs_review"
    assert task.result == {"status": "needs_review"}
    assert await store.request_cancel(task_id) is False


def test_api_approval_endpoint_resolves_a_pending_supervisor_gate(client):
    import threading
    import time

    outcome = []
    request_started = threading.Event()
    details = {
        "task": "Delete temporary data",
        "items": [{"category": "destructive_or_deletion"}],
    }

    def wait_for_approval():
        request_started.set()
        outcome.append(api_approval_broker.request("supervisor_high_impact_action", details))

    worker = threading.Thread(target=wait_for_approval)
    worker.start()
    assert request_started.wait(timeout=1)
    pending = []
    for _ in range(100):
        pending = api_approval_broker.list()
        if pending:
            break
        time.sleep(0.01)
    assert pending

    listed = client.get("/api/v1/approvals")
    assert listed.status_code == 200
    assert listed.json()["approvals"][0]["details"]["task"] == "Delete temporary data"
    assert client.post(
        f"/api/v1/approvals/{pending[0]['id']}/resolve",
        json={"approved": "yes"},
    ).status_code == 400
    resolved = client.post(
        f"/api/v1/approvals/{pending[0]['id']}/resolve",
        json={"approved": True},
    )
    worker.join(timeout=2)

    assert resolved.status_code == 200
    assert not worker.is_alive()
    assert outcome == [True]


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost.evil:5173",
        "http://localhost:9000",
        "https://localhost:5173",
        "null",
        "http://testserver",
    ],
)
def test_api_mutations_reject_origins_outside_local_ui_allowlist(client, origin):
    response = client.post(
        "/api/v1/approvals/not-pending/resolve",
        json={"approved": True},
        headers={"Origin": origin},
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8765",
        "http://127.0.0.1:8765",
    ],
)
def test_api_mutations_accept_configured_local_ui_origins(client, origin):
    response = client.post(
        "/api/v1/approvals/not-pending/resolve",
        json={"approved": True},
        headers={"Origin": origin},
    )

    assert response.status_code == 404


def test_api_mutations_continue_to_accept_requests_without_origin(client):
    response = client.post(
        "/api/v1/approvals/not-pending/resolve",
        json={"approved": True},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_task_store_preserves_planning_failure_status_and_error():
    store = TaskStore()
    task_id = await store.create("Build a project")

    await store.set_result(
        task_id,
        {"status": "planning_failed"},
        error="Invalid planner output",
        status="planning_failed",
    )

    task = await store.get(task_id)
    assert task.status == "planning_failed"
    assert task.error == "Invalid planner output"


@pytest.mark.asyncio
async def test_task_store_rejects_unknown_final_status():
    store = TaskStore()
    task_id = await store.create("Build a project")

    with pytest.raises(ValueError, match="Invalid final task status"):
        await store.set_result(task_id, {}, status="mysterious")


@pytest.mark.asyncio
async def test_task_store_restores_durable_state_and_ordered_events(tmp_path):
    from ui.session_store import UISessionStore

    persistence = UISessionStore(tmp_path / "sessions.db")
    store = TaskStore(persistence=persistence)
    task_id = await store.create("Build and verify a local project")
    await store.update_status(task_id, "running")
    await store.add_event(task_id, "step_started", {"step_number": 1})
    await store.add_message(task_id, "assistant", "Project is ready.")
    await store.set_result(task_id, {"status": "completed"})
    await store.add_event(task_id, "task_completed", {"status": "completed"})

    restored = TaskStore(persistence=UISessionStore(tmp_path / "sessions.db"))
    task = await restored.get(task_id)

    assert task is not None
    assert task.status == "completed"
    assert task.result == {"status": "completed"}
    assert [event.type for event in task.events] == ["step_started", "task_completed"]
    assert task.events[0].data == {"step_number": 1}
    assert task.messages[-1].content == "Project is ready."


@pytest.mark.asyncio
async def test_api_task_recovery_does_not_interrupt_ui_owned_tasks(tmp_path):
    from ui.session_store import UISessionStore

    persistence = UISessionStore(tmp_path / "sessions.db")
    now = datetime.now().astimezone().isoformat()
    persistence.save({
        "id": "ui-live-task",
        "owner": "ui",
        "prompt": "Continue UI task",
        "status": "running",
        "created_at": now,
        "updated_at": now,
        "messages": [],
        "events": [],
    })

    TaskStore(persistence=persistence)

    assert persistence.get("ui-live-task")["status"] == "running"


@pytest.mark.asyncio
async def test_background_task_persists_gateway_review_status(tmp_path, monkeypatch):
    import api.app as api_app

    store = TaskStore()
    task_id = await store.create("Build and verify a project")
    report = {
        "status": "needs_review",
        "summary": {
            "total_steps": 1,
            "completed_steps": 1,
            "failed_steps": 0,
            "unassigned_steps": 0,
        },
    }
    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={},
        orchestrator_factory=lambda: SimpleNamespace(run=lambda *_args, **_kwargs: report),
    )
    hub.intent_router = AraniRouter(
        llm=SimpleNamespace(generate=lambda **_kw: '{"intent":"TASK","reason":"Build request"}')
    )
    monkeypatch.setattr(api_app, "task_store", store)
    monkeypatch.setattr(api_app, "gateway", hub)

    await api_app.execute_task_background(task_id, "Build and verify a project")

    task = await store.get(task_id)
    assert task.status == "needs_review"
    assert task.result == report
    assert any(
        event.type == "task_finished" and event.data["status"] == "needs_review"
        for event in task.events
    )


@pytest.mark.asyncio
async def test_task_store_list():
    """Test listing tasks."""
    store = TaskStore()
    
    for i in range(5):
        await store.create(f"prompt {i}")
    
    tasks, total = await store.list_tasks(limit=2)
    assert len(tasks) == 2
    assert total == 5


@pytest.mark.asyncio
async def test_task_store_subscribe():
    """Test subscribing to events."""
    store = TaskStore()
    task_id = await store.create("test")
    
    queue = await store.subscribe(task_id)
    assert queue is not None
    
    await store.add_event(task_id, "test_event", {"data": "test"})
    
    # Should receive event
    event = await asyncio.wait_for(queue.get(), timeout=1.0)
    assert event["type"] == "test_event"
    
    await store.unsubscribe(task_id, queue)


def test_health_endpoint(client):
    """Test health check endpoint."""
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert "version" in data


def test_chat_endpoint(client):
    """Test chat/task submission endpoint."""
    response = client.post(
        "/api/v1/chat",
        json={"prompt": "test prompt"}
    )
    assert response.status_code in (200, 503)  # 503 if Arani not ready
    if response.status_code == 200:
        data = response.json()
        assert "task_id" in data
        assert data["status"] == "queued"


def test_get_task_endpoint(client):
    """Test retrieving a task."""
    # First create a task
    create_response = client.post(
        "/api/v1/chat",
        json={"prompt": "test"}
    )
    
    if create_response.status_code != 200:
        pytest.skip("API not ready")
    
    task_id = create_response.json()["task_id"]
    
    # Then retrieve it
    response = client.get(f"/api/v1/tasks/{task_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == task_id
    assert data["prompt"] == "test"


def test_get_nonexistent_task(client):
    """Test retrieving a task that doesn't exist."""
    response = client.get("/api/v1/tasks/nonexistent")
    assert response.status_code == 404


def test_list_tasks_endpoint(client):
    """Test listing tasks."""
    response = client.get("/api/v1/tasks?limit=10&offset=0")
    assert response.status_code == 200
    data = response.json()
    assert "tasks" in data
    assert "total" in data
    assert data["limit"] == 10


def test_list_tasks_pagination(client):
    """Test pagination parameters."""
    response = client.get("/api/v1/tasks?limit=5&offset=0")
    assert response.status_code == 200
    data = response.json()
    assert data["limit"] == 5
    assert data["offset"] == 0


def test_list_tasks_limit_validation(client):
    """Test pagination limit validation."""
    # Limit above max should fail validation
    response = client.get("/api/v1/tasks?limit=1000&offset=0")
    assert response.status_code == 422  # Validation error


def test_models_endpoint(client):
    """Test models listing endpoint."""
    response = client.get("/api/v1/models")
    assert response.status_code == 200
    data = response.json()
    assert "models" in data
    assert len(data["models"]) > 0
