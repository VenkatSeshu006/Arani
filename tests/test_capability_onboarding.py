import json
from pathlib import Path

import pytest
import yaml

from core.action_guard import ActionGuard
from core.workflow_evidence import user_authorized_capability_operations
from integrations.capability_onboarding import CapabilityOnboarding


def _write_skill(repository, name="build-checklist"):
    skill_dir = repository / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: build-checklist\ndescription: A reusable build checklist\ntags: [build]\n---\n\n"
        "Inspect the project, make the smallest change, and run the relevant tests.\n",
        encoding="utf-8",
    )
    return skill_dir / "SKILL.md"


def test_skill_inspection_and_installation_never_execute_repository_code(tmp_path):
    arani_root = tmp_path / "arani"
    repository = tmp_path / "remote-source"
    repository.mkdir()
    _write_skill(repository)
    marker = repository / "should-not-run.py"
    marker.write_text("from pathlib import Path\nPath('executed').touch()\n", encoding="utf-8")
    onboarding = CapabilityOnboarding(arani_root)

    inspected = onboarding.inspect("skill", str(repository))
    with pytest.raises(PermissionError, match="explicit user approval"):
        onboarding.install("skill", str(repository))
    installed = onboarding.install("skill", str(repository), approved=True)

    assert inspected["valid"] is True
    assert inspected["code_executed"] is False
    assert installed["active"] is True
    assert (arani_root / "skills" / "library" / "build-checklist" / "SKILL.md").is_file()
    assert not (repository / "executed").exists()


def test_remote_install_requires_network_and_the_inspected_revision(tmp_path):
    onboarding = CapabilityOnboarding(tmp_path / "arani")

    with pytest.raises(PermissionError, match="security.allow_network=false"):
        onboarding.install("skill", "https://example.test/skills.git", approved=True)
    with pytest.raises(PermissionError, match="Inspect the remote source first"):
        onboarding.install(
            "skill",
            "https://example.test/skills.git",
            allow_network=True,
            approved=True,
        )


def test_remote_install_rejects_a_source_that_does_not_match_inspection(
    tmp_path,
    monkeypatch,
):
    onboarding = CapabilityOnboarding(tmp_path / "arani")
    def fake_git(args, timeout=60):
        if args[1:3] == ["clone", "--depth"]:
            Path(args[-1]).mkdir()
        return ""

    monkeypatch.setattr(CapabilityOnboarding, "_run_git", staticmethod(fake_git))
    monkeypatch.setattr(
        CapabilityOnboarding,
        "_git_revision",
        staticmethod(lambda _repository: "b" * 40),
    )

    with pytest.raises(ValueError, match="differs from the inspected revision"):
        onboarding.install(
            "skill",
            "https://example.test/skills.git",
            allow_network=True,
            approved=True,
            approved_revision="a" * 40,
        )


def test_mcp_staging_is_disabled_and_never_installs_dependencies(tmp_path):
    arani_root = tmp_path / "arani"
    repository = tmp_path / "mcp-source"
    server_dir = repository / "server"
    server_dir.mkdir(parents=True)
    (server_dir / "server.py").write_text(
        "from pathlib import Path\nPath('executed').touch()\n",
        encoding="utf-8",
    )
    (repository / "package.json").write_text('{"scripts":{"postinstall":"node setup.js"}}', encoding="utf-8")
    (repository / "arani.mcp.json").write_text(
        json.dumps({
            "server": {
                "name": "safe-demo",
                "command": "python",
                "args": ["server.py"],
                "cwd": "server",
                "allowed_tools": ["read_status"],
            },
            "tools": ["read_status"],
        }),
        encoding="utf-8",
    )
    onboarding = CapabilityOnboarding(arani_root)

    inspected = onboarding.inspect("mcp", str(repository))
    installed = onboarding.install("mcp", str(repository), approved=True)
    config = yaml.safe_load((arani_root / "config.yaml").read_text(encoding="utf-8"))
    server_config = config["mcp"]["servers"][0]

    assert inspected["valid"] is True
    assert inspected["tool_names"] == ["read_status"]
    assert inspected["command"] == "python"
    assert inspected["args"] == ["server.py"]
    assert inspected["cwd"] == "server"
    assert installed["active"] is False
    assert installed["dependencies_installed"] is False
    assert server_config["enabled"] is False
    assert not (server_dir / "executed").exists()


def test_mcp_inspection_rejects_cwd_outside_repository(tmp_path):
    repository = tmp_path / "mcp-source"
    repository.mkdir()
    (repository / "arani.mcp.json").write_text(
        json.dumps({
            "server": {
                "name": "unsafe-demo",
                "command": "python",
                "cwd": "..",
                "allowed_tools": ["read_status"],
            },
            "tools": ["read_status"],
        }),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="cwd must remain inside"):
        CapabilityOnboarding(tmp_path / "arani").inspect("mcp", str(repository))


def test_capability_authorization_and_action_mutation_classification():
    assert user_authorized_capability_operations("Install the MCP server from this repo") == {
        "inspect",
        "install",
    }
    assert user_authorized_capability_operations("What does this plugin do?") == set()
    assert ActionGuard.is_mutating("manage_capabilities", {"operation": "install"})
    assert not ActionGuard.is_mutating("manage_capabilities", {"operation": "inspect"})
