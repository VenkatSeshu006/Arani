import json
from types import SimpleNamespace

from starlette.testclient import TestClient

from core.gateway import AraniGatewayHub
from core.harness_learning import ExperienceLibrary, ExperienceReflector
from integrations.plugins.manager import PluginManager
from tools.registry import ToolRegistry
import ui.server as ui


def test_registry_tracks_install_and_persistent_disable(tmp_path, monkeypatch):
    manager = PluginManager(tmp_path / "plugins", tmp_path / "data/arani_plugins.json")
    manager.init_plugin("alpha")
    manager.init_plugin("beta")
    manager.registry_path().write_text(json.dumps({"plugins": [{"id": "alpha"}, {"id": "available"}]}))
    monkeypatch.setattr(ui, "ROOT", tmp_path)
    monkeypatch.delenv("ARANI_API_TOKEN", raising=False)
    with TestClient(ui.app) as client:
        url = "/api/v1/plugins"
        records = client.get(url).json()["plugins"]
        assert sorted(p["id"] for p in records) == ["alpha", "available", "beta"]
        assert manager.search_registry("beta_ping")[0]["installed"]
        assert client.post(url + "/beta", json={"enabled": False}, headers={"origin": "https://example.com"}).status_code == 403
        assert client.post(url + "/beta", json={"enabled": False}).status_code == 200
        assert "beta" not in manager.load_enabled(ToolRegistry())
        assert client.post(url + "/available", json={"enabled": True}).status_code == 400
        assert client.post(url + "/beta", json={"enabled": True}).status_code == 200
        registry = ToolRegistry()
        manager.load_enabled(registry)
        assert registry.execute("beta_ping", {})["reply"] == "pong"


def test_desktop_learns_from_failed_plan_and_reuses_after_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(ui, "ROOT", tmp_path)
    monkeypatch.setattr(ui, "WORKSPACE_ROOT", tmp_path / "workspace")
    (tmp_path / "config.yaml").write_text("agent: {runtime: pi}")
    prompts = []

    def draft(**kwargs):
        system = kwargs["system_prompt"]
        prompts.append(system)
        if "Omit table headers" in system or "Previous output invalid" in system:
            return "Deployment | Check recovery\nBackups | Restore a sample | Confirm its checksum"
        return "I can explain how to make a deck."

    monkeypatch.setattr(ui, "AraniLLM", lambda **kw: SimpleNamespace(chat=draft, model_id="local-1.5b"))
    for filename in ("first", "second"):
        dashboard = ui.Dashboard()
        key = dashboard.submit(f"Create a 2-slide PPT about deployment. Save as {filename}.pptx")
        dashboard.pool.shutdown(wait=True)
        assert dashboard.tasks[key]["status"] == "completed"
        assert (tmp_path / "workspace" / f"{filename}.pptx").exists()
    assert len(prompts) == 3
    assert "Omit table headers" not in prompts[0]
    assert "Omit table headers" in prompts[2]
    entries = ExperienceLibrary(tmp_path / "data/harness_library").list_entries()
    assert len(entries) == 1 and entries[0]["confidence"] == "high"
    assert "first.pptx" not in str(entries)


def test_failed_pytest_does_not_claim_a_repair(tmp_path):
    lib = ExperienceLibrary(tmp_path)
    reflector = ExperienceReflector(lib)
    result = {"agent": "PiAgentRuntime", "status": "incomplete",
              "tool_calls": [{"tool": "run_pytest", "status": "failed"}]}
    assert reflector.reflect_and_record("test Python", result)["confidence"] == "medium"
    result["status"] = "completed"
    result["tool_calls"].append({"tool": "run_pytest", "status": "success"})
    assert reflector.reflect_and_record("test Python", result)["confidence"] == "high"
    assert len(lib.list_entries()) == 1


def test_pi_failure_is_not_replayed(tmp_path, monkeypatch):
    from core.pi_runtime import PiAgentRuntime

    calls = []
    def fail(self, task, **kwargs):
        calls.append(task)
        return {"agent": "PiAgentRuntime", "status": "failed",
                "tool_calls": [{"tool": "write_file", "status": "failed"}]}
    monkeypatch.setattr(PiAgentRuntime, "run", fail)
    hub = AraniGatewayHub(arani_root=tmp_path, config={
        "agent": {"runtime": "pi"}, "model": {"chat_model": "m1", "task_model": "m2"},
        "workspace": {"root": str(tmp_path / "workspace")},
        "harness_learning": {"auto_probe_on_failure": True}})
    hub.handle_request("Create a file called sample.txt", mode="agent")
    assert len(calls) == 1
    assert "write_file" in hub.experience_library.list_entries()[0]["cue"]

def test_reflection_uses_real_chat_contract_and_measured_evidence(tmp_path):
    class Model:
        def chat(self, messages, system_prompt, max_tokens):
            assert "secret-customer" not in messages[0]["content"]
            return json.dumps({"domain": "wrong", "cue": "writing code", "lesson": "Check the result",
                               "confidence": "high", "evidence": "made-up result"})

    result = ExperienceReflector(ExperienceLibrary(tmp_path), llm=Model()).reflect_and_record(
        "fix code for secret-customer", {"status": "failed", "summary": {"failed_steps": 1}})
    assert result["domain"] == "coding"
    assert result["confidence"] == "medium"
    assert "failed=1" in result["evidence"]
    assert "secret-customer" not in result["task_id"]

def test_local_plugin_doctor_no_model(tmp_path):
    from core.pi_runtime import PiAgentRuntime
    from core.router import AraniRouter
    from integrations.plugins.manager import plugin_command

    def fail():
        raise AssertionError("Plugin health checks should not need a model")

    runtime = PiAgentRuntime(llm_factory=fail, config={"workspace": {"root": str(tmp_path)}})
    report = runtime.run("check plugins")
    assert report["status"] == "completed"
    assert "open-higgsfield" in report["answer"] and "cloudflare" in report["answer"]
    assert AraniRouter().classify("list plugins")["intent"] == "TASK"
    assert plugin_command("please do not enable plugin scout") is None
    assert plugin_command("enable plugin scout") == ("enable", "scout")


def test_status_read_does_not_interrupt_live_task(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from ui.session_store import UISessionStore

    store = UISessionStore(tmp_path / "test.db")
    now = datetime.now(timezone.utc).isoformat()
    store.save({"id": "live", "status": "running", "prompt": "Example", "created_at": now, "updated_at": now})
    monkeypatch.setattr(ui.dashboard, "store", store)
    with TestClient(ui.app) as client:
        assert client.get("/api/v1/tasks").json()["tasks"][0]["status"] == "running"
    assert store.get("live")["status"] == "running"
