import asyncio
from types import SimpleNamespace
from unittest.mock import Mock
import json

import pytest
from fastapi.testclient import TestClient

import api.app as backend
from api.task_store import TaskStore
from core.llm import AraniLLM
from core.pi_runtime import PiAgentRuntime
from core.verified_tasks import VerifiedTask, _primary_source


def test_restart_rediscovers_loopback(monkeypatch):
    responses = iter([
        {"running": False, "state": "not_running"},
        {"running": True, "state": "ready", "webUrls": ["https://remote.example/", "http://127.0.0.1:52221"]},
    ])
    commands = []

    def run(cmd, **kwargs):
        commands.append(cmd[2])
        if cmd[2] == "status":
            return SimpleNamespace(stdout=json.dumps(next(responses)))

    monkeypatch.setattr("core.llm.subprocess.run", run)
    monkeypatch.setattr("core.llm.time.sleep", lambda _: None)
    assert AraniLLM.ensure_foundry_ready() == "http://127.0.0.1:52221/v1"
    assert commands == ["status", "start", "status"]


def test_retry_one_completion_only(monkeypatch):
    llm = AraniLLM.__new__(AraniLLM)
    llm.model_id = "unit"
    llm.base_url = "http://127.0.0.1:5555/v1"
    llm.client = Mock()
    monkeypatch.setattr(AraniLLM, "_active_local_model", "unit")
    llm.client.chat.completions.create.side_effect = [ConnectionRefusedError(), "ok"]
    llm._reconnect_local = Mock()
    llm._ensure_model_loaded = Mock(return_value=True)
    assert llm._create_completion_with_autoload({"model": "unit"}) == "ok"
    llm._reconnect_local.assert_called_once()
    assert llm.client.chat.completions.create.call_count == 2


def test_tool_call_example_parses():
    assert PiAgentRuntime._parse_tool_call(
        '<tool_call>{"name":"run_pytest","arguments":{"relative_path":"."}}</tool_call>'
    ) == ("run_pytest", {"relative_path": "."})


def test_pi_approval_gate_applies_to_verified_and_regular_calls():
    registry = Mock()
    approve = Mock(return_value=False)
    runtime = PiAgentRuntime(registry=registry, approval_callback=approve)
    with pytest.raises(PermissionError):
        runtime.execute("write_file", {"relative_path": "x"})
    with pytest.raises(PermissionError):
        VerifiedTask(runtime, {"write_file": {}}).call("write_file", relative_path="x")
    registry.execute.assert_not_called()
    approve.return_value = True
    registry.execute.return_value = "PYTEST STATUS: PASSED\nExit code: 0"
    runtime.execute("run_pytest", {})
    registry.execute.assert_called_once_with("run_pytest", {})


def test_task_replay_http_and_socket(monkeypatch):
    store = TaskStore()
    monkeypatch.setattr(backend, "task_store", store)
    monkeypatch.delenv("ARANI_API_TOKEN", raising=False)
    task = asyncio.run(store.create("query"))
    asyncio.run(store.add_event(task, "progress", {"step": 1}))
    asyncio.run(store.set_result(task, "done", status="completed"))
    client = TestClient(backend.app)
    page = client.get(f"/api/v1/tasks/{task}/events").json()
    with client.websocket_connect(f"/api/v1/ws?task_id={task}") as ws:
        assert ws.receive_json() == page
    assert page["next_cursor"] == 1
    assert not store.subscribers[task]


def test_credible_sources_match_real_host_and_path():
    assert _primary_source("https://www.epa.gov/recycle/solar")
    assert _primary_source("https://lab.university.edu/research")
    for url in ["https://epa.gov.example.org/p", "https://example.org/epa.gov", "https://epa.gov/",
                "https://epa.gov@outside.example/a", "http://epa.gov/x"]:
        assert not _primary_source(url)


@pytest.mark.parametrize("records, expected", [([], 2), ([{"tool": "write_file", "status": "success"}], 1)])
def test_probe_is_bounded_and_never_replays_tools(monkeypatch, tmp_path, records, expected):
    from core.gateway import AraniGatewayHub
    run = Mock(side_effect=[
        {"status": "incomplete", "tool_calls": records, "answer": "No plan"},
        {"status": "completed", "tool_calls": [], "answer": "Planned"},
    ])
    monkeypatch.setattr(PiAgentRuntime, "run", run)
    hub = AraniGatewayHub(arani_root=tmp_path, config={
        "agent": {"runtime": "pi"}, "harness_learning": {"auto_probe_on_failure": True},
        "workspace": {"root": str(tmp_path)},
    })
    hub.handle_request("fix tricky parser", mode="agent")
    assert run.call_count == expected
