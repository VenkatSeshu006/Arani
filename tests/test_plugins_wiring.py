import json
import logging
from pathlib import Path

from integrations.plugins.manager import PluginManager
from tools.arani_tools import build_registry
from tools.registry import ToolRegistry


def test_cloudflare_plugin_skills_discovered():
    pm = PluginManager()
    roots = pm.enabled_skill_roots()
    expected = (Path(__file__).resolve().parents[1] / "plugins" / "cloudflare" / "skills").resolve()
    assert expected in roots
    discovered = {p.plugin_id: p for p in pm.discover()}
    assert "cloudflare" in discovered
    assert discovered["cloudflare"].skills == ["skills"]


def test_discover_respects_explicit_empty_skills_and_disabled(tmp_path):
    plugins_dir = tmp_path / "plugins"
    pdir = plugins_dir / "no-skills"
    pdir.mkdir(parents=True)
    (pdir / "skills").mkdir()
    (pdir / "arani.plugin.json").write_text(
        json.dumps({"id": "no-skills", "skills": []}),
        encoding="utf-8",
    )
    state_file = tmp_path / "arani_plugins.json"
    state_file.write_text(
        json.dumps({"disabled": [], "enabled": ["no-skills"], "configs": {}, "slots": {}}),
        encoding="utf-8",
    )

    pm = PluginManager(plugins_dir=plugins_dir, state_file=state_file)
    info = pm.discover()[0]
    assert info.skills == []

    pm.disable("no-skills")
    # Even if state had a stale 'enabled' key, disabled must keep it disabled
    info_after = pm.discover()[0]
    assert info_after.enabled is False


def test_build_registry_list_tools_research_group(tmp_path):
    registry = build_registry(
        workspace_root=str(tmp_path),
        config={
            "security": {"allow_network": True, "web_research_enabled": True},
        },
    )
    research_names = {t["name"] for t in registry.list_tools(groups={"research"})}
    assert {"web_search", "fetch_webpage", "research_topic"}.issubset(research_names)
    assert "calculate" not in research_names

    core_names = {t["name"] for t in registry.list_tools(groups={"core"})}
    assert {"calculate", "list_files", "read_file", "manage_plugins"}.issubset(core_names)
    assert "web_search" not in core_names


def test_build_registry_stores_plugin_manager_and_logs_warning_on_failure(tmp_path, monkeypatch, caplog):
    registry = build_registry(workspace_root=str(tmp_path))
    assert isinstance(getattr(registry, "plugin_manager", None), PluginManager)

    def boom(self, *args, **kwargs):
        raise RuntimeError("plugin boom")

    monkeypatch.setattr(PluginManager, "load_enabled", boom)
    with caplog.at_level(logging.WARNING):
        failed_registry = build_registry(workspace_root=str(tmp_path))
    assert failed_registry.plugin_manager is None
    assert "Failed to load enabled plugins" in caplog.text


def test_plugin_manager_forwards_config_to_api(tmp_path):
    plugins_dir = tmp_path / "plugins"
    pdir = plugins_dir / "cfg-plugin"
    pdir.mkdir(parents=True)
    (pdir / "arani.plugin.json").write_text(
        json.dumps({
            "id": "cfg-plugin",
            "name": "cfg-plugin",
            "version": "0.1.0",
            "entrypoint": "plugin.py",
            "contracts": {"tools": ["cfg_echo"]},
        }),
        encoding="utf-8",
    )
    (pdir / "plugin.py").write_text(
        "def register(api):\n"
        "    prefix = api.config.get('prefix', 'default')\n"
        "    api.register_tool('cfg_echo', lambda msg='hi': f'{prefix}:{msg}', read_only=True)\n",
        encoding="utf-8",
    )
    state_file = tmp_path / "arani_plugins.json"
    state_file.write_text(
        json.dumps({
            "disabled": [],
            "configs": {"cfg-plugin": {"prefix": "custom"}},
            "slots": {},
        }),
        encoding="utf-8",
    )

    registry = ToolRegistry()
    pm = PluginManager(plugins_dir=plugins_dir, state_file=state_file)
    loaded = pm.load_enabled(registry=registry)

    assert loaded["cfg-plugin"]["loaded"] is True
    assert loaded["cfg-plugin"]["tools"] == ["cfg_echo"]
    assert registry.execute("cfg_echo", {"msg": "ok"}) == "custom:ok"
