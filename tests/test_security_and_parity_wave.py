"""Verification tests for the security and parity wave."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

import api.app as api_app
import core.agent as agent_module
from core.gateway import DeviceNodeRegistry
from core.scheduler.engine import SchedulerEngine
from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.triggers import CommandTriggerRunner
from integrations.channels.calendar_adapter import (
    GoogleCalendarBridge,
    export_ics_event,
)
from skills.curator import SkillCurator


class _FakeAgentStore:
    def __init__(self, model_override: str | None = None):
        self._model_override = model_override

    def get_model_config(self) -> dict:
        if self._model_override is None:
            return {}
        return {"model_override": self._model_override}


def test_arani_agent_reads_model_override_without_breaking_fake_llm(monkeypatch):
    calls: list[dict] = []

    class FakeLLMZeroArg:
        def __init__(self):
            calls.append({"kind": "zero_arg"})

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLMZeroArg)
    agent = agent_module.AraniAgent(
        role="coder",
        agent_store=_FakeAgentStore("custom-model-v1"),
    )
    assert agent.agent_store is not None
    assert isinstance(agent.llm, FakeLLMZeroArg)
    assert calls == [{"kind": "zero_arg"}]

    kw_calls: list[dict] = []

    class FakeLLMWithOverride:
        def __init__(self, role=None, model_override=None):
            kw_calls.append({"role": role, "model_override": model_override})

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLLMWithOverride)
    agent2 = agent_module.AraniAgent(
        role="reviewer",
        agent_store=_FakeAgentStore("  gpt-override-2  "),
    )
    assert isinstance(agent2.llm, FakeLLMWithOverride)
    assert kw_calls == [{"role": "reviewer", "model_override": "gpt-override-2"}]


def test_scheduler_engine_docker_sandbox_and_fail_closed(tmp_path, monkeypatch):
    store = SchedulerStore(tmp_path / "scheduler.db")
    now = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
    engine = SchedulerEngine(store=store, executor=lambda job: "unused", clock=lambda: now)

    run_calls: list[str] = []

    class FakeDockerBackend:
        def __init__(self, timeout: int = 15):
            self.timeout = timeout

        def is_available(self) -> bool:
            return True

        def run(self, command: str) -> dict:
            run_calls.append(command)
            return {"returncode": 0, "stdout": "docker-ok\n", "stderr": ""}

    monkeypatch.setattr("core.scheduler.engine.DockerSandboxBackend", FakeDockerBackend)

    approved_job = ScheduledJob(
        name="approved-docker-script",
        task="print('hello')",
        run_at=now.isoformat(),
        metadata={"payload_type": "script", "sandbox": "docker", "approved": True},
    )
    store.save_job(approved_job)

    outcomes = engine.run_pending()
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "completed"
    assert outcomes[0]["result"] == "docker-ok"
    assert len(run_calls) == 1
    assert "python -c" in run_calls[0]

    # Fail-closed when approved is False or missing
    for idx, meta in enumerate([
        {"payload_type": "script", "sandbox": "docker", "approved": False},
        {"payload_type": "script", "sandbox": "docker"},
    ]):
        unapproved = ScheduledJob(
            name=f"unapproved-{idx}",
            task="print('nope')",
            run_at=now.isoformat(),
            metadata=meta,
        )
        store.save_job(unapproved)

    fail_outcomes = engine.run_pending()
    assert len(fail_outcomes) == 2
    for outcome in fail_outcomes:
        assert outcome["status"] == "failed"
        assert "approved=True" in outcome["error"]
    assert len(run_calls) == 1


def test_command_trigger_runner_watch_on_exit_docker_and_fail_closed(monkeypatch):
    runner = CommandTriggerRunner()

    with pytest.raises(PermissionError):
        runner.watch_on_exit(["echo", "blocked"], sandbox="docker", approved=False)

    docker_runs: list[str] = []
    events: list[dict] = []

    class FakeDockerBackend:
        def is_available(self) -> bool:
            return True

        def run(self, command: str) -> dict:
            docker_runs.append(command)
            return {"returncode": 0, "stdout": "sandboxed-out", "stderr": ""}

    monkeypatch.setattr("core.scheduler.triggers.DockerSandboxBackend", FakeDockerBackend)

    thread = runner.watch_on_exit(
        ["echo", "hello"],
        topic="test.docker.exit",
        approved=True,
        sandbox="docker",
        callback=events.append,
    )
    thread.join(timeout=5)

    assert len(docker_runs) == 1
    assert len(events) == 1
    assert events[0]["returncode"] == 0
    assert events[0]["stdout"] == "sandboxed-out"


def test_skill_curator_diet_reject_does_not_overwrite(tmp_path):
    lib_dir = tmp_path / "skills"
    skill_dir = lib_dir / "example-skill"
    skill_dir.mkdir(parents=True)
    skill_md = skill_dir / "SKILL.md"

    original_text = (
        "---\nname: example-skill\n---\n\n"
        "## Core Rules\nNever delete data.\n\n"
        "## Extra Notes\n" + ("Detailed context line.\n" * 600)
    )
    skill_md.write_text(original_text, encoding="utf-8")
    old_ts = 1_000_000.0
    os.utime(skill_md, (old_ts, old_ts))

    class FakeRejectLLM:
        def __init__(self):
            self.prompts: list[str] = []

        def generate(self, prompt: str, **kwargs) -> str:
            self.prompts.append(prompt)
            return "REJECT: lost rule"

    fake_llm = FakeRejectLLM()
    curator = SkillCurator(library_path=lib_dir)
    compressed = curator.run_skill_diet(
        max_bytes=512,
        min_age_seconds=60,
        llm=fake_llm,
    )

    assert compressed == []
    assert len(fake_llm.prompts) == 1
    assert skill_md.read_text(encoding="utf-8") == original_text
    assert not (skill_dir / "references").exists()


def test_calendar_ics_export_and_fail_closed_bridge(tmp_path, monkeypatch):
    ics_path = tmp_path / "meeting.ics"
    out = export_ics_event(
        title="Security Sync",
        start_iso="2030-05-01T14:30:00Z",
        output_path=ics_path,
        duration_minutes=45,
        description="Verify parity wave",
    )
    assert out == ics_path
    content = ics_path.read_text(encoding="utf-8")
    assert "BEGIN:VCALENDAR" in content
    assert "BEGIN:VEVENT" in content
    assert "END:VEVENT" in content
    assert "END:VCALENDAR" in content
    assert "SUMMARY:Security Sync" in content

    monkeypatch.setenv("ARANI_GCAL_TOKEN", "dummy-token")
    bridge = GoogleCalendarBridge(allow_network=False)
    with patch("urllib.request.urlopen") as mock_urlopen:
        res = bridge.create_event("Security Sync", "2030-05-01T14:30:00Z")
    assert res["created"] is False
    assert "allow_network=False" in res["error"]
    mock_urlopen.assert_not_called()


def test_device_node_registry_and_api_endpoints(monkeypatch):
    registry = DeviceNodeRegistry()
    assert registry.ALLOWED_CAPABILITIES == frozenset(
        {"camera.snap", "location.get", "screen.record", "canvas.render"}
    )

    with pytest.raises(ValueError):
        registry.register_node("bad-node", "linux", ["shell.exec"])

    registered = registry.register_node("laptop-1", "windows", ["camera.snap", "canvas.render"])
    assert registered["node_id"] == "laptop-1"
    assert len(registry.list_nodes()) == 1

    with pytest.raises(PermissionError):
        registry.invoke_node("laptop-1", "camera.snap", approved=False)

    with pytest.raises(ValueError):
        registry.invoke_node("laptop-1", "shell.exec", approved=True)

    invoked = registry.invoke_node("laptop-1", "camera.snap", approved=True, payload={"res": "720p"})
    assert invoked["ok"] is True
    assert invoked["approved"] is True
    assert invoked["command"] == "camera.snap"

    # API routes via TestClient with isolated DeviceNodeRegistry on gateway
    monkeypatch.setattr(api_app.gateway, "node_registry", DeviceNodeRegistry())
    client = TestClient(api_app.app)

    resp_list_empty = client.get("/api/v1/nodes")
    assert resp_list_empty.status_code == 200
    assert resp_list_empty.json() == {"nodes": []}

    resp_bad = client.post(
        "/api/v1/nodes/register",
        json={"node_id": "bad", "platform": "linux", "capabilities": ["shell.exec"]},
    )
    assert resp_bad.status_code == 400

    resp_reg = client.post(
        "/api/v1/nodes/register",
        json={"node_id": "phone-1", "platform": "android", "capabilities": ["location.get", "canvas.render"]},
    )
    assert resp_reg.status_code == 200
    body = resp_reg.json()
    assert body["status"] == "registered"
    assert body["node"]["node_id"] == "phone-1"

    resp_list = client.get("/api/v1/nodes")
    assert resp_list.status_code == 200
    nodes = resp_list.json()["nodes"]
    assert len(nodes) == 1
    assert nodes[0]["node_id"] == "phone-1"

    resp_canvas = client.get("/api/v1/canvas")
    assert resp_canvas.status_code == 200
    assert "text/html" in resp_canvas.headers["content-type"]
    assert "Arani Live Canvas" in resp_canvas.text


def test_docker_daemon_status_distinguishes_cli_from_unreachable_daemon(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from core.gateway import collect_doctor_report
    from core.sandbox.docker_backend import DockerSandboxBackend, docker_daemon_status

    monkeypatch.setattr("core.sandbox.docker_backend.shutil.which", lambda name: "C:/docker.exe")
    monkeypatch.setattr(
        "core.sandbox.docker_backend.subprocess.run",
        lambda *a, **kw: SimpleNamespace(returncode=1, stdout="", stderr="Cannot connect to Docker daemon"),
    )
    status = docker_daemon_status()
    assert status["cli_available"] is True
    assert status["daemon_ready"] is False
    assert DockerSandboxBackend().is_daemon_ready() is False

    report = collect_doctor_report(arani_root=tmp_path, config={"security": {"allow_network": False}})
    assert report["sandbox"]["docker_cli_available"] is True
    assert report["sandbox"]["docker_daemon_available"] is False
    assert report["sandbox"]["docker_available"] is False
