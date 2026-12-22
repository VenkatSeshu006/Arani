"""Inspect and stage repository-backed skills and MCP servers safely."""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Iterator
from urllib.parse import urlparse

import yaml

from integrations.mcp.config import MCPServerConfig


class CapabilityOnboarding:
    """Provide inspect-first, revision-pinned onboarding without executing source."""

    def __init__(self, arani_root: str | Path):
        self.arani_root = Path(arani_root).resolve()

    @contextmanager
    def _source(
        self,
        spec: str,
        *,
        allow_network: bool,
        approved_revision: str | None = None,
        require_approved_revision: bool = False,
    ) -> Iterator[tuple[Path, str | None]]:
        target = str(spec or "").strip()
        local_path = Path(target)
        if local_path.is_dir():
            if approved_revision:
                raise ValueError("A local directory does not have a remote approved_revision.")
            yield local_path.resolve(), None
            return

        parsed = urlparse(target)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise ValueError("Capability source must be a local directory or an HTTP(S) Git repository URL.")
        if not allow_network:
            raise PermissionError("Remote capability inspection blocked (security.allow_network=false).")
        if require_approved_revision and not approved_revision:
            raise PermissionError(
                "Inspect the remote source first and provide its exact approved_revision before installation."
            )
        if approved_revision and not re.fullmatch(r"[a-fA-F0-9]{40,64}", approved_revision):
            raise ValueError("approved_revision must be the full Git commit hash returned by inspection.")

        with tempfile.TemporaryDirectory(prefix="arani-capability-") as temp_dir:
            repository = Path(temp_dir) / "repository"
            self._run_git(["git", "clone", "--depth", "1", target, str(repository)])
            revision = self._git_revision(repository)
            if approved_revision and revision != approved_revision:
                self._run_git([
                    "git", "-C", str(repository), "fetch", "--depth", "1",
                    "origin", approved_revision,
                ])
                self._run_git([
                    "git", "-C", str(repository), "checkout", "--detach",
                    approved_revision,
                ])
                revision = self._git_revision(repository)
            if approved_revision and revision != approved_revision:
                raise ValueError("Repository revision differs from the inspected revision; installation refused.")
            yield repository, revision

    @staticmethod
    def _run_git(args: list[str], timeout: int = 60) -> str:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(f"Git staging failed: {result.stderr.strip()[:300]}")
        return result.stdout.strip()

    @classmethod
    def _git_revision(cls, repository: Path) -> str:
        revision = cls._run_git(["git", "-C", str(repository), "rev-parse", "HEAD"], timeout=10)
        if not re.fullmatch(r"[a-fA-F0-9]{40,64}", revision):
            raise RuntimeError("Git returned an invalid inspected revision.")
        return revision

    @staticmethod
    def _dependency_files(root: Path) -> list[str]:
        return [
            name for name in (
                "requirements.txt", "pyproject.toml", "package.json",
                "package-lock.json", "Cargo.toml", "go.mod",
            )
            if (root / name).is_file()
        ]

    @staticmethod
    def _skill_file(root: Path, skill_path: str | None) -> Path:
        if skill_path:
            candidate = (root / skill_path).resolve()
            try:
                candidate.relative_to(root.resolve())
            except ValueError:
                raise ValueError("Skill path must remain inside the inspected repository.") from None
            if candidate.name != "SKILL.md" or not candidate.is_file():
                raise FileNotFoundError("skill_path must identify an existing SKILL.md.")
            return candidate

        matches = [
            path for path in root.rglob("SKILL.md")
            if ".git" not in path.parts
        ]
        if len(matches) != 1:
            raise ValueError(
                f"Expected exactly one SKILL.md; found {len(matches)}. Specify skill_path explicitly."
            )
        return matches[0].resolve()

    def _inspect_skill(self, root: Path, skill_path: str | None) -> dict:
        from security.prompt_guard import scan_untrusted_text
        from skills.loader import SkillLoader
        from skills.manager import SkillManager, MAX_SKILL_INSTRUCTIONS_CHARS

        file_path = self._skill_file(root, skill_path)
        try:
            file_path.relative_to(root.resolve())
        except ValueError:
            raise ValueError("Skill file resolves outside the inspected repository.") from None
        if file_path.stat().st_size > MAX_SKILL_INSTRUCTIONS_CHARS + 4096:
            raise ValueError("SKILL.md exceeds the supported size limit.")
        skill = SkillLoader._parse_skill_file(file_path, file_path.parent)
        slug = SkillManager.slugify(skill.name)
        if len(skill.instructions) > MAX_SKILL_INSTRUCTIONS_CHARS:
            raise ValueError("Skill instructions exceed the supported size limit.")
        hits = scan_untrusted_text(skill.instructions)
        return {
            "capability": "skill",
            "name": slug,
            "description": skill.description,
            "tags": list(skill.tags),
            "source_path": str(file_path.relative_to(root.resolve())),
            "valid": not hits,
            "issues": [f"Untrusted instruction pattern detected: {hit['rule']}" for hit in hits],
            "dependencies": self._dependency_files(root),
            "code_executed": False,
        }

    @staticmethod
    def _mcp_manifest(root: Path) -> dict:
        manifest_path = root / "arani.mcp.json"
        if not manifest_path.is_file():
            raise FileNotFoundError("MCP repository must provide a arani.mcp.json manifest.")
        try:
            raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Could not read arani.mcp.json: {exc}") from exc
        if not isinstance(raw, dict):
            raise ValueError("arani.mcp.json must contain a JSON object.")
        server = raw.get("server")
        if not isinstance(server, dict):
            raise ValueError("arani.mcp.json must contain a server object.")
        config = dict(server)
        config["enabled"] = False
        try:
            parsed = MCPServerConfig.from_dict(config)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid MCP server configuration: {exc}") from exc
        declared_tools = raw.get("tools")
        if not isinstance(declared_tools, list) or not all(
            isinstance(tool, str) and tool.strip() for tool in declared_tools
        ):
            raise ValueError("arani.mcp.json must declare a tools list.")
        if parsed.allowed_tools and not set(parsed.allowed_tools).issubset(set(declared_tools)):
            raise ValueError("MCP allowed_tools must be included in the manifest tools list.")
        cwd = config.get("cwd")
        if cwd:
            if Path(cwd).is_absolute():
                raise ValueError("MCP cwd must be a relative path inside the inspected repository.")
            resolved_cwd = (root / cwd).resolve()
            try:
                resolved_cwd.relative_to(root.resolve())
            except ValueError:
                raise ValueError("MCP cwd must remain inside the inspected repository.") from None
            if not resolved_cwd.is_dir():
                raise FileNotFoundError(f"MCP cwd does not exist: {cwd}")
        return {
            "server": parsed,
            "raw_server": config,
            "tools": declared_tools,
        }

    def _inspect_mcp(self, root: Path) -> dict:
        inspected = self._mcp_manifest(root)
        server = inspected["server"]
        return {
            "capability": "mcp",
            "name": server.name,
            "transport": server.transport,
            "command": server.command if server.transport == "stdio" else None,
            "args": list(server.args),
            "url": server.url if server.transport == "http" else None,
            "cwd": server.cwd,
            "environment_variables": sorted((server.env or {}).keys()),
            "tool_names": list(inspected["tools"]),
            "allowed_tools": list(server.allowed_tools),
            "dependency_files": self._dependency_files(root),
            "valid": True,
            "issues": [],
            "activation": "disabled until explicitly enabled in config.yaml",
            "code_executed": False,
        }

    def _auto(self, spec, allow_network, skill_path, *, install=False, revision=None):
        from integrations.plugins.manager import PluginManager
        from integrations.plugins.repository import detect, install_cli, resolve

        source = resolve(spec, allow_network)
        manager = PluginManager(self.arani_root / "plugins", self.arani_root / "data/arani_plugins.json")
        with self._source(source, allow_network=allow_network, approved_revision=revision,
                          require_approved_revision=install) as (root, commit):
            self._reject_symlinks(root)
            details = detect(self, root, source, skill_path)
            details.update(source=source, revision=commit)
            if not install:
                return details
            if not details["valid"]:
                raise ValueError(f"Inspection failed: {details['issues']}")
            kind = details["capability"]
            if kind == "skill":
                return self._install_skill(root, skill_path)
            if kind == "mcp":
                return self._install_mcp(root)
            if kind == "plugin":
                if (manager.plugins_dir / details["plugin_id"]).exists():
                    raise FileExistsError("Plugin already installed. Refusing to overwrite it.")
                return manager._install_from_dir(root)
            return install_cli(manager, root, details, allow_network)

    def inspect(
        self,
        capability: str,
        spec: str,
        *,
        allow_network: bool = False,
        skill_path: str | None = None,
    ) -> dict:
        kind = str(capability or "").strip().lower()
        if kind == "auto":
            return self._auto(spec, allow_network, skill_path)
        if kind == "plugin":
            from integrations.plugins.manager import PluginManager

            manager = PluginManager(
                self.arani_root / "plugins",
                self.arani_root / "data" / "arani_plugins.json",
            )
            return manager.inspect_repository(spec, allow_network=allow_network)
        if kind not in {"skill", "mcp"}:
            raise ValueError("capability must be 'plugin', 'skill', or 'mcp'.")

        with self._source(spec, allow_network=allow_network) as (root, revision):
            self._reject_symlinks(root)
            details = (
                self._inspect_skill(root, skill_path)
                if kind == "skill"
                else self._inspect_mcp(root)
            )
            return {
                "source": str(spec),
                "revision": revision,
                **details,
            }

    @staticmethod
    def _reject_symlinks(root: Path) -> None:
        for path in root.rglob("*"):
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError(f"Repository contains a symlink; installation refused: {path.relative_to(root)}")

    def _install_skill(self, root: Path, skill_path: str | None) -> dict:
        from skills.loader import SkillLoader
        from skills.manager import SkillManager

        skill_file = self._skill_file(root, skill_path)
        skill = SkillLoader._parse_skill_file(skill_file, skill_file.parent)
        manager = SkillManager(self.arani_root / "skills" / "library")
        slug = manager.slugify(skill.name)
        result = manager.create_skill(
            name=slug,
            description=skill.description,
            instructions=skill.instructions,
            tags=skill.tags,
        )
        return {
            "installed": True,
            "capability": "skill",
            "name": slug,
            "path": str(manager.loader.library_path / slug / "SKILL.md"),
            "active": True,
            "code_executed": False,
            "skill": result["skill"],
        }

    def _install_mcp(self, root: Path) -> dict:
        inspected = self._mcp_manifest(root)
        self._reject_symlinks(root)
        source_config = inspected["raw_server"]
        server_name = inspected["server"].name
        destination = self.arani_root / "integrations" / "mcp_servers" / server_name
        if destination.exists():
            raise FileExistsError(f"MCP server '{server_name}' is already staged at {destination}.")

        config_path = self.arani_root / "config.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
        config = config if isinstance(config, dict) else {}
        mcp_config = config.setdefault("mcp", {})
        if not isinstance(mcp_config, dict):
            raise ValueError("config.yaml mcp section must be a mapping.")
        servers = mcp_config.setdefault("servers", [])
        if not isinstance(servers, list):
            raise ValueError("config.yaml mcp.servers must be a list.")
        if any(isinstance(item, dict) and item.get("name") == server_name for item in servers):
            raise FileExistsError(f"MCP server '{server_name}' is already present in config.yaml.")

        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(root, destination)
        config_entry = dict(source_config)
        config_entry["enabled"] = False
        config_entry["cwd"] = str((destination / str(source_config.get("cwd") or ".")).resolve())
        servers.append(config_entry)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        temp_config = config_path.with_suffix(config_path.suffix + ".tmp")
        try:
            temp_config.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            temp_config.replace(config_path)
        except Exception:
            shutil.rmtree(destination)
            if temp_config.exists():
                temp_config.unlink()
            raise
        return {
            "installed": True,
            "capability": "mcp",
            "name": server_name,
            "path": str(destination),
            "active": False,
            "requires_restart": True,
            "dependencies_installed": False,
            "code_executed": False,
        }

    def install(
        self,
        capability: str,
        spec: str,
        *,
        allow_network: bool = False,
        approved: bool = False,
        approved_revision: str | None = None,
        skill_path: str | None = None,
    ) -> dict:
        if not approved:
            raise PermissionError("Capability installation requires explicit user approval.")
        kind = str(capability or "").strip().lower()
        if kind == "auto":
            return self._auto(spec, allow_network, skill_path, install=True, revision=approved_revision)
        if kind == "plugin":
            from integrations.plugins.manager import PluginManager

            manager = PluginManager(
                self.arani_root / "plugins",
                self.arani_root / "data" / "arani_plugins.json",
            )
            return manager.install(
                spec,
                allow_network=allow_network,
                approved=True,
                approved_revision=approved_revision,
            )
        if kind not in {"skill", "mcp"}:
            raise ValueError("capability must be 'plugin', 'skill', or 'mcp'.")

        with self._source(
            spec,
            allow_network=allow_network,
            approved_revision=approved_revision,
            require_approved_revision=True,
        ) as (root, revision):
            if approved_revision and revision != approved_revision:
                raise ValueError("Repository revision differs from the inspected revision; installation refused.")
            self._reject_symlinks(root)
            inspected = (
                self._inspect_skill(root, skill_path)
                if kind == "skill"
                else self._inspect_mcp(root)
            )
            if not inspected.get("valid", True):
                raise ValueError(f"Capability inspection failed: {inspected.get('issues')}")
            if kind == "skill":
                return self._install_skill(root, skill_path)
            return self._install_mcp(root)


def onboard_url_capability(
    arani_root: str | Path,
    config: dict | None,
    url: str,
    *,
    goal: str = "",
    limit: int = 5,
    web=None,
) -> dict:
    """Safely crawl a project/docs URL into KnowledgeStore, inspect git repo if applicable, record memory, and draft a skill."""
    from urllib.parse import urlparse
    from memory.knowledge import KnowledgeStore
    from memory.manager import MemoryManager
    from skills.manager import SkillManager
    from tools.crawler import crawl
    from tools.web_intelligence import WebIntelligence

    root = Path(arani_root)
    cfg = config or {}
    sec = cfg.get("security") or {}
    allow_net = bool(sec.get("allow_network", False))
    if not allow_net or not bool(sec.get("web_research_enabled", False)):
        raise PermissionError("Network/web research is disabled in Arani security configuration.")

    wi = web or WebIntelligence()
    safety = wi.inspect_url_safety(url)
    if not safety.get("safe"):
        raise ValueError(f"Blocked unsafe URL ({url}): {safety.get('reason', 'Failed safety check.')}")

    crawl_res = crawl(root, cfg, url, limit=min(max(int(limit or 5), 1), 15), web=wi)

    parsed = urlparse(url)
    slug_base = (parsed.path.strip("/").replace("/", "-") or parsed.hostname or "project")[:48]
    workspace_root = Path((cfg.get("workspace") or {}).get("root") or (root / "workspace" / "projects"))
    model_cfg = cfg.get("model") or {}
    store = KnowledgeStore(
        root / "data" / "arani_knowledge.db",
        workspace_root,
        embedding_model=str(model_cfg.get("embedding_model") or "").strip(),
        model_url=str(model_cfg.get("base_url") or "http://127.0.0.1:64733/v1").strip(),
    )
    query_str = (goal or slug_base).strip()
    passages = store.search(query_str, limit=5, mode="hybrid") if query_str else []

    repo_inspection = None
    is_git_url = "github.com/" in url.lower() or url.lower().endswith(".git")
    if is_git_url:
        try:
            repo_inspection = CapabilityOnboarding(root).inspect(url, allow_network=allow_net)
        except Exception as exc:
            repo_inspection = {"error": str(exc)[:200]}

    summary_note = (
        f"Onboarded URL {url} ({crawl_res.get('indexed', 0)} page(s) indexed into KnowledgeStore)"
        + (f" for goal: {goal.strip()}" if goal.strip() else "")
    )
    mem = MemoryManager(db_path=root / "memory" / "arani_memory.db")
    mem.remember(summary_note, category="fact", project="capabilities")

    snippet_text = "\n".join(
        f"- [source: {p['path']}] {' '.join(str(p.get('text') or '').split())[:240]}"
        for p in passages[:3]
    ) or f"- Source URL: {url}"
    draft = SkillManager(root / "skills" / "library").create_draft(
        name=f"onboard-{slug_base}",
        description=f"Capability onboarded from {url}" + (f": {goal[:120]}" if goal else ""),
        instructions=(
            f"Reference URL: {url}\n"
            f"Goal: {goal or 'Integrate and use this capability in Arani.'}\n\n"
            f"Extracted knowledge passages:\n{snippet_text}\n\n"
            "Use `knowledge_search` to retrieve full details before implementing or invoking."
        ),
        tags=["onboarded", parsed.hostname or "web"],
    )

    return {
        "status": "completed",
        "url": url,
        "crawl": crawl_res,
        "passages": passages[:5],
        "repo_inspection": repo_inspection,
        "skill_draft": draft,
        "memory_recorded": True,
        "content_is_untrusted": True,
    }
