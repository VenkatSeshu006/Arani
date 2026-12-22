import json
import shutil

import pytest

from integrations.capability_onboarding import CapabilityOnboarding
from integrations.plugins.manager import PluginManager
from integrations.plugins.repository import resolve
from tools.registry import ToolRegistry


def test_python_repository_to_callable_plugin(tmp_path):
    root, repo = tmp_path / "arani", tmp_path / "my-demo"
    repo.mkdir()
    (repo / "main.py").write_text("import sys\nprint(sys.argv[1])\n")
    service = CapabilityOnboarding(root)
    spec = str(repo)
    assert service.inspect("auto", spec)["setup"] is None
    with pytest.raises(PermissionError):
        service.install("auto", spec)
    item = service.install("auto", spec, approved=True)
    manager = PluginManager(root / "plugins", root / "data/arani_plugins.json")
    registry = ToolRegistry()
    assert manager.load_enabled(registry)[item["plugin_id"]]["loaded"]
    assert registry.execute(item["tool"], {"args": ["hello & bye"]})["stdout"].strip() == "hello & bye"
    with pytest.raises(FileExistsError):
        service.install("auto", spec, approved=True)
    manager.disable(item["plugin_id"])
    assert not manager.load_enabled(ToolRegistry())


@pytest.mark.skipif(not shutil.which("node"), reason="Node unavailable")
def test_node_plugin_auto(tmp_path):
    repo = tmp_path / "node-demo"
    repo.mkdir()
    (repo / "package.json").write_text(json.dumps({"bin": {"demo": "./demo.js"}}))
    (repo / "demo.js").write_text("console.log(process.argv[2])")
    service = CapabilityOnboarding(tmp_path)
    item = service.install("auto", str(repo), approved=True)
    reg = ToolRegistry()
    PluginManager(tmp_path / "plugins", tmp_path / "data/arani_plugins.json").load_enabled(reg)
    assert reg.execute(item["tool"], {"args": ["ok"]})["stdout"].strip() == "ok"


def test_offline_setup_and_unsupported_project(tmp_path):
    repo = tmp_path / "demo"
    repo.mkdir()
    service = CapabilityOnboarding(tmp_path)
    assert not service.inspect("auto", str(repo))["valid"]
    (repo / "cli.py").write_text("raise RuntimeError()")
    (repo / "requirements.txt").write_text("")
    assert "pip" in service.inspect("auto", str(repo))["setup"]
    with pytest.raises(PermissionError):
        service.install("auto", str(repo), approved=True)
    assert not (tmp_path / "plugins").exists()


def test_default_off_override_and_failure_isolation(tmp_path):
    pm = PluginManager(tmp_path / "plugins", tmp_path / "state.json")
    bad = pm.init_plugin("broken")
    (bad / "plugin.py").write_text("def register(api):\n    api.register_tool('broken_ping', print)\n    raise RuntimeError('broken')\n")
    good = pm.init_plugin("good")
    (good / "arani.plugin.json").write_text(json.dumps({"id": "good", "enabledByDefault": False}))
    assert not pm.discover()[1].enabled
    pm.enable("good")
    reg = ToolRegistry()
    result = pm.load_enabled(reg, isolate_errors=True)
    assert result["good"]["loaded"] and not result["broken"]["loaded"]
    assert [t["name"] for t in reg.list_tools()] == ["good_ping"]


def test_repository_request():
    from arani import _resolve_nl_slash_intent
    assert resolve("owner/project", False) == "https://github.com/owner/project"
    assert _resolve_nl_slash_intent("Install GitHub repo owner/project as a plugin") == "/plugins install owner/project"
    assert _resolve_nl_slash_intent("How do I install owner/project?") is None
    with pytest.raises(PermissionError):
        resolve("project", False)


def test_scout_direct_queries_and_network_gate(tmp_path, monkeypatch):
    import arani
    output = []
    monkeypatch.setattr(arani.console, "print", output.append)
    assert arani._handle_slash_command("/skills match GitHub @octocat", None, [], None, tmp_path)
    assert "Scout" in output[0]
    from tools.external.scout import profile_query, profile_reply
    for query in ("Show me the GitHub profile for @octocat", "look up octocat on github",
                  "github @octocat", "https://github.com/octocat", "octocat's GitHub profile"):
        assert profile_query(query) == ("github", "octocat")
    for query in ("install github", "What is GitHub?", "github.com/org/repo",
                  "https://github.com/kiryano/Scout", "find trending on TikTok",
                  "show my LinkedIn profile", "github profile for foo/bar", "search the web for octocat"):
        assert profile_query(query) is None, query
    assert profile_query("https://www.linkedin.com/in/example/") == ("linkedin", "example")
    assert profile_query("https://www.youtube.com/@example") == ("youtube", "example")
    assert profile_reply("GitHub @octocat", {}, tmp_path, object())["status"] == "incomplete"


def test_scout_empty_output_and_timeout(tmp_path, monkeypatch):
    from tools.external.scout import ScoutTools
    import subprocess
    scout = ScoutTools(tmp_path)
    monkeypatch.setattr(scout, "_python_exe", lambda: "python")
    for payload in ("", "null", "{}", "bad JSON", '{"error":"unavailable"}'):
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 0, payload))
        assert not scout.scout_scrape_profile("github", "octocat")["success"]

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("python", 45)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert not scout.scout_scrape_profile("github", "octocat")["success"]


def test_scout_direct_chat_and_runtime(tmp_path, monkeypatch):
    from core.frontdoor import handle_message
    from core.gateway import AraniGatewayHub
    from core.pi_runtime import PiAgentRuntime
    from tools.registry import ToolRegistry
    import tools.arani_tools

    config = {"security": {"allow_network": True}}
    registry = ToolRegistry()
    registry.plugin_status = {"scout": {"tools": ["scout_scrape_profile"]}}
    calls = []

    def lookup(platform, username):
        calls.append((platform, username))
        return {"success": True, "profile": {"full_name": "The Octocat", "public_repos": 0}}

    registry.register(name="scout_scrape_profile", description="Test", function=lookup)
    monkeypatch.setattr(tools.arani_tools, "build_registry", lambda **kwargs: registry)
    hub = AraniGatewayHub(arani_root=tmp_path, config=config)
    query = "Look up @octocat on GitHub"
    for reply in (handle_message(query, "cli", "local", hub=hub), hub.handle_request(query, mode="chat"),
                  PiAgentRuntime(registry=registry, config=config).run(query)):
        assert reply["status"] == "completed"
        assert "The Octocat" in reply["answer"] and "Public repos: 0" in reply["answer"]
    assert calls == [("github", "octocat")] * 3
    assert not PiAgentRuntime._is_tool_allowed("scout_scrape_profile", True)
    registry.plugin_status.clear()
    assert handle_message(query, "cli", "local", hub=hub)["status"] == "incomplete"
    assert len(calls) == 3


def test_bundled_plugin_health_and_network_gate(tmp_path):
    from tools.arani_tools import build_registry
    registry = build_registry(str(tmp_path), config={"security": {"allow_network": False}})
    info = registry.plugin_status["open-higgsfield"]
    assert info["tools"] == ["higgsfield_studio", "higgsfield_catalog"]
    assert info["health"]["network"] == "disabled"
    assert registry.plugin_status["scout"]["tools"] == []

def test_studio_mapper_without_paid_call(monkeypatch):
    from tools.external import higgsfield as hf
    if not hf.studio_status()["dependencies"]:
        pytest.skip("Studio dependencies absent")
    assert any(model["id"] == "flux-2" for model in hf.studio_catalog()["models"])
    monkeypatch.setenv("ARANI_HIGGSFIELD_KEY", "test:only")
    monkeypatch.setenv("HF_API_BASE_URL", "https://example.test")
    monkeypatch.setattr(hf, "_request_json", lambda method, url, key, payload: (url, payload))
    url, body = hf.studio_submit("flux-2", "landscape")
    assert url.endswith("/flux-2-pro") and body["prompt"] == "landscape"

def test_real_python_setup_with_empty_requirements(tmp_path, monkeypatch):
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setenv("PIP_DISABLE_PIP_VERSION_CHECK", "1")
    repo = tmp_path / "demo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("")
    (repo / "main.py").write_text("import sys; print(sys.prefix != sys.base_prefix)")
    service = CapabilityOnboarding(tmp_path)
    info = service.install("auto", str(repo), approved=True, allow_network=True)
    registry = ToolRegistry()
    PluginManager(tmp_path / "plugins", tmp_path / "data/arani_plugins.json").load_enabled(registry)
    assert registry.execute(info["tool"], {"args": []})["stdout"].strip() == "True"
