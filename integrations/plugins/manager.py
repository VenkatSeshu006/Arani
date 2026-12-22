"""Plugin Manager for Arani (manifest-first, fail-closed)."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.util
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable
import urllib.request
import zipfile


MANIFEST_NAMES = ("arani.plugin.json", "forge.plugin.json", "openclaw.plugin.json", "plugin.json")
PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
VALID_SLOTS = ("memory", "context-engine")


@dataclass
class PluginInfo:
    plugin_id: str
    name: str
    version: str
    description: str
    path: Path
    manifest_file: Path
    enabled: bool = True
    kind: str = "general"
    entrypoint: str | None = None
    skills: list[str] = field(default_factory=list)
    declared_tools: list[str] = field(default_factory=list)
    config_schema: dict[str, Any] = field(default_factory=dict)
    valid: bool = True
    error: str | None = None


class AraniPluginAPI:
    """Scoped registration API passed to a plugin's register(api) function."""

    def __init__(
        self,
        plugin: PluginInfo,
        registry=None,
        channel_registry=None,
        hooks: dict[str, list[Callable]] | None = None,
        config: dict[str, Any] | None = None,
    ):
        self.health = {}
        self.plugin = plugin
        self._registry = registry
        self._channel_registry = channel_registry
        self._hooks = hooks if hooks is not None else {}
        self.config: dict[str, Any] = dict(config) if isinstance(config, dict) else {}
        self.registered_tools: list[str] = []
        self.registered_channels: list[str] = []
        self.registered_hooks: list[str] = []

    def register_tool(
        self,
        name: str,
        function: Callable,
        description: str = "",
        *,
        read_only: bool = False,
        group: str | None = None,
    ) -> str:
        clean = str(name or "").strip()
        if not clean:
            raise ValueError("Plugin tool name must be non-empty.")
        allowed = self.plugin.declared_tools
        if allowed and clean not in allowed:
            raise PermissionError(
                f"Plugin '{self.plugin.plugin_id}' tried to register undeclared tool '{clean}' "
                f"(allowed by contracts.tools: {allowed})."
            )
        if self._registry is not None:
            self._registry.register(
                name=clean,
                description=description or f"Plugin tool from {self.plugin.plugin_id}",
                function=function,
                group=group,
            )
        if not read_only:
            try:
                from core.action_guard import ActionGuard
                ActionGuard.MUTATING_TOOLS.add(clean)
            except Exception:
                pass
        self.registered_tools.append(clean)
        return clean

    def register_channel(self, adapter) -> str:
        if self._channel_registry is not None:
            self._channel_registry.register(adapter)
        ch_name = getattr(adapter, "name", type(adapter).__name__)
        self.registered_channels.append(ch_name)
        return ch_name

    def register_hook(self, event: str, handler: Callable) -> None:
        ev = str(event or "").strip()
        if not ev or not callable(handler):
            raise ValueError("Hook requires event name and callable handler.")
        self._hooks.setdefault(ev, []).append(handler)
        self.registered_hooks.append(ev)


def plugin_command(text):
    """Recognize exact local management requests without a model or network call."""
    raw = text.strip().rstrip(".!?")
    if re.fullmatch(r"(?:list|show)(?: me)?(?: all)?(?: installed)? plugins", raw, re.I):
        return "list", ""
    if re.fullmatch(r"(?:check|diagnose|validate)(?: all)? plugins", raw, re.I):
        return "doctor", ""
    match = re.fullmatch(r"(enable|disable|validate) (?:the )?(?:plugin ([\w-]+)|([\w-]+) plugin)", raw, re.I)
    if match:
        return match[1].lower(), (match[2] or match[3]).lower()
    return None


def run_plugin_command(registry, command):
    operation, pid = command
    try:
        result = registry.execute("manage_plugins", {"operation": operation, "plugin_id": pid})
        if operation in {"list", "doctor"}:
            lines = []
            for row in result:
                status = "enabled" if row["enabled"] else "disabled"
                if operation == "doctor" and row["enabled"]:
                    runtime = row.get("runtime") or {}
                    status = "loaded" if runtime.get("loaded") else "load failed"
                    health = runtime.get("health", {})
                    if not health.get("installed", True):
                        status += ", setup required"
                    if health.get("network") == "disabled":
                        status += ", network disabled"
                    if health.get("api_configured") is False:
                        status += ", API credentials missing"
                lines.append(f"{row['id']} ({status})")
            answer = "\n".join(lines) or "No installed plugins."
        elif operation == "validate":
            answer = json.dumps(result)
        else:
            answer = f"{pid} {operation}d for new tasks."
        ok = not isinstance(result, dict) or result.get("valid", True)
    except (ValueError, OSError) as exc:
        answer, ok = str(exc), False
    return {"agent": "PluginManager", "answer": answer, "status": "completed" if ok else "failed",
            "tool_calls": [{"tool": "manage_plugins", "status": "success" if ok else "failed"}]}


class PluginManager:
    """Discovers, validates, enables/disables, and loads supported plugins."""

    def __init__(
        self,
        plugins_dir: str | Path | None = None,
        state_file: str | Path | None = None,
    ):
        root = Path(__file__).resolve().parents[2]
        self.plugins_dir = Path(plugins_dir) if plugins_dir else (root / "plugins")
        self.state_file = Path(state_file) if state_file else (root / "data" / "arani_plugins.json")
        self.hooks: dict[str, list[Callable]] = {}

    def _load_state(self) -> dict[str, Any]:
        if not self.state_file.exists():
            return {"disabled": [], "configs": {}, "slots": {}}
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "enabled": list(data.get("enabled", [])),
                    "disabled": list(data.get("disabled", [])),
                    "configs": dict(data.get("configs", {})),
                    "slots": dict(data.get("slots", {})),
                }
        except Exception:
            pass
        return {"disabled": [], "configs": {}, "slots": {}}

    def _save_state(self, state: dict[str, Any]) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.state_file.parent, delete=False) as draft:
            draft.write(json.dumps(state, indent=2).encode("utf-8"))
        try:
            Path(draft.name).replace(self.state_file)
        finally:
            Path(draft.name).unlink(missing_ok=True)

    @staticmethod
    def _find_manifest(plugin_dir: Path) -> Path | None:
        for fname in MANIFEST_NAMES:
            cand = plugin_dir / fname
            if cand.is_file():
                return cand
        return None

    def discover(self) -> list[PluginInfo]:
        if not self.plugins_dir.is_dir():
            return []
        state = self._load_state()
        disabled = set(state.get("disabled", []))
        plugins: list[PluginInfo] = []

        for entry in sorted(self.plugins_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith((".", "_")):
                continue
            manifest_path = self._find_manifest(entry)
            if manifest_path is None:
                continue
            try:
                raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                pid = str(raw.get("id") or entry.name).strip()
                if not PLUGIN_ID_RE.fullmatch(pid):
                    raise ValueError(f"Invalid plugin id: {pid}")
                contracts = raw.get("contracts") or {}
                tools = list(contracts.get("tools", [])) if isinstance(contracts, dict) else []
                raw_skills = raw.get("skills")
                if isinstance(raw_skills, list):
                    skills = list(raw_skills)
                elif raw_skills is None and (entry / "skills").is_dir():
                    skills = ["skills"]
                else:
                    skills = []
                schema = raw.get("configSchema") if isinstance(raw.get("configSchema"), dict) else {}
                enabled_default = bool(raw.get("enabledByDefault", True))
                enabled = (pid not in disabled) and (enabled_default or pid in state.get("enabled", []))
                entrypoint = raw.get("entrypoint")
                if not entrypoint and (entry / "plugin.py").is_file():
                    entrypoint = "plugin.py"
                plugins.append(PluginInfo(
                    plugin_id=pid,
                    name=str(raw.get("name") or pid),
                    version=str(raw.get("version") or "0.1.0"),
                    description=str(raw.get("description") or ""),
                    path=entry.resolve(),
                    manifest_file=manifest_path.resolve(),
                    enabled=enabled,
                    kind=str(raw.get("kind") or "general"),
                    entrypoint=entrypoint,
                    skills=skills,
                    declared_tools=tools,
                    config_schema=schema,
                ))
            except Exception as exc:
                plugins.append(PluginInfo(
                    plugin_id=entry.name,
                    name=entry.name,
                    version="0.0.0",
                    description="",
                    path=entry.resolve(),
                    manifest_file=manifest_path.resolve(),
                    enabled=False,
                    valid=False,
                    error=str(exc),
                ))
        return plugins

    def validate(self, plugin_id: str) -> dict[str, Any]:
        matches = [p for p in self.discover() if p.plugin_id == plugin_id]
        if not matches:
            return {"valid": False, "error": f"Plugin '{plugin_id}' not found."}
        info = matches[0]
        if not info.valid:
            return {"valid": False, "error": info.error}
        issues: list[str] = []
        if info.entrypoint:
            ep = (info.path / info.entrypoint).resolve()
            try:
                ep.relative_to(info.path)
            except ValueError:
                issues.append(f"Entrypoint escapes plugin dir: {info.entrypoint}")
            if not ep.is_file():
                issues.append(f"Entrypoint missing: {info.entrypoint}")
        for rel_skill in info.skills:
            sdir = (info.path / rel_skill).resolve()
            try:
                sdir.relative_to(info.path)
            except ValueError:
                issues.append(f"Skill path escapes plugin dir: {rel_skill}")
                continue
            for md in sdir.rglob("SKILL.md"):
                try:
                    from security.prompt_guard import scan_untrusted_text
                    hits = scan_untrusted_text(md.read_text(encoding="utf-8"))
                    if hits:
                        issues.append(f"Prompt-injection pattern in {md.name}: {hits[0]['rule']}")
                except Exception:
                    pass
        return {"valid": len(issues) == 0, "plugin_id": plugin_id, "issues": issues}

    def enable(self, plugin_id: str) -> bool:
        state = self._load_state()
        disabled = set(state.get("disabled", []))
        disabled.discard(plugin_id)
        state["enabled"] = sorted(set(state.get("enabled", [])) | {plugin_id})
        state["disabled"] = sorted(disabled)
        self._save_state(state)
        return True

    def disable(self, plugin_id: str) -> bool:
        state = self._load_state()
        disabled = set(state.get("disabled", []))
        disabled.add(plugin_id)
        state["enabled"] = sorted(set(state.get("enabled", [])) - {plugin_id})
        state["disabled"] = sorted(disabled)
        self._save_state(state)
        return True

    def init_plugin(self, plugin_id: str, description: str = "Custom Arani plugin") -> Path:
        if not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise ValueError(f"Invalid plugin id '{plugin_id}' (use lowercase a-z, 0-9, -, _).")
        target = self.plugins_dir / plugin_id
        target.mkdir(parents=True, exist_ok=False)
        tool_name = f"{plugin_id.replace('-', '_')}_ping"
        manifest = {
            "id": plugin_id,
            "name": plugin_id,
            "version": "0.1.0",
            "description": description,
            "entrypoint": "plugin.py",
            "skills": ["skills"],
            "contracts": {"tools": [tool_name]},
            "configSchema": {"type": "object", "properties": {}},
        }
        (target / "arani.plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (target / "plugin.py").write_text(
            f'"""Arani plugin: {plugin_id}"""\n\n\n'
            f"def register(api):\n"
            f'    api.register_tool("{tool_name}", lambda message="pong": {{"plugin": "{plugin_id}", "reply": message}}, description="Ping {plugin_id}.", read_only=True)\n',
            encoding="utf-8",
        )
        sdir = target / "skills" / plugin_id
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "SKILL.md").write_text(
            f"---\nname: {plugin_id}\ndescription: {description}\ntags: [{plugin_id}, plugin]\n---\n\n"
            f"# {plugin_id}\n\nUse `{tool_name}` when the user asks about `{plugin_id}`.\n",
            encoding="utf-8",
        )
        return target

    def enabled_skill_roots(self) -> list[Path]:
        roots: list[Path] = []
        for info in self.discover():
            if not info.enabled or not info.valid:
                continue
            for rel in info.skills:
                cand = (info.path / rel).resolve()
                try:
                    cand.relative_to(info.path)
                except ValueError:
                    continue
                if cand.is_dir():
                    roots.append(cand)
        return roots

    def load_enabled(self, registry=None, channel_registry=None, *, filesystem=None,
                     network_enabled=False, isolate_errors=False) -> dict[str, Any]:
        loaded: dict[str, Any] = {}
        configs = self._load_state().get("configs", {})
        for info in self.discover():
            if not info.enabled or not info.valid:
                continue
            val = self.validate(info.plugin_id)
            if not val.get("valid"):
                loaded[info.plugin_id] = {"loaded": False, "error": "; ".join(val.get("issues", []))}
                continue
            plugin_cfg = configs.get(info.plugin_id) if info.plugin_id in configs else configs.get(info.name, {})
            if not isinstance(plugin_cfg, dict):
                plugin_cfg = {}
            api = AraniPluginAPI(
                info,
                registry=registry,
                channel_registry=channel_registry,
                hooks=self.hooks,
                config=plugin_cfg,
            )
            api.filesystem = filesystem
            api.network_enabled = network_enabled
            try:
                if info.entrypoint:
                    ep = (info.path / info.entrypoint).resolve()
                    spec = importlib.util.spec_from_file_location(f"arani_plugin_{info.plugin_id}", ep)
                    if spec and spec.loader:
                        mod = importlib.util.module_from_spec(spec)
                        spec.loader.exec_module(mod)
                        reg_fn = getattr(mod, "register", None)
                        if callable(reg_fn):
                            reg_fn(api)
                        else:
                            raise ValueError("Plugin entrypoint must define register(api)")
                    else:
                        raise ValueError("Cannot load plugin entrypoint")
            except Exception as exc:
                if not isolate_errors:
                    raise
                for name in api.registered_tools:
                    registry.unregister(name)
                loaded[info.plugin_id] = {"loaded": False, "error": str(exc)}
                continue
            loaded[info.plugin_id] = {
                "loaded": True,
                "tools": api.registered_tools,
                "health": api.health,
                "channels": api.registered_channels,
                "hooks": api.registered_hooks,
                "skills": info.skills,
            }
        return loaded

    # ------------------------------------------------------------------
    # Exclusive Runtime Slots (memory / context-engine)
    # ------------------------------------------------------------------

    def get_slots(self) -> dict[str, str | None]:
        slots = self._load_state().get("slots", {})
        return {slot: slots.get(slot) for slot in VALID_SLOTS}

    def set_slot(self, slot_name: str, plugin_id: str | None) -> dict[str, str | None]:
        slot = str(slot_name or "").strip().lower()
        if slot not in VALID_SLOTS:
            raise ValueError(f"Unsupported slot '{slot_name}'. Valid slots: {VALID_SLOTS}")
        state = self._load_state()
        slots = dict(state.get("slots", {}))
        if not plugin_id:
            slots.pop(slot, None)
        else:
            matches = [p for p in self.discover() if p.plugin_id == plugin_id]
            if not matches:
                raise FileNotFoundError(f"Plugin '{plugin_id}' is not installed.")
            if matches[0].kind not in (slot, "general"):
                raise ValueError(f"Plugin '{plugin_id}' has kind '{matches[0].kind}', incompatible with slot '{slot}'.")
            slots[slot] = plugin_id
        state["slots"] = slots
        self._save_state(state)
        return self.get_slots()

    # ------------------------------------------------------------------
    # Arani Plugin Registry & Remote/Local Install + Chat Authoring
    # ------------------------------------------------------------------

    def registry_path(self) -> Path:
        return self.plugins_dir / "registry.json"

    def search_registry(
        self,
        query: str = "",
        *,
        registry_url: str | None = None,
        allow_network: bool = False,
    ) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        local_reg = self.registry_path()
        if local_reg.is_file():
            try:
                data = json.loads(local_reg.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    entries.extend(data.get("plugins", []))
                elif isinstance(data, list):
                    entries.extend(data)
            except Exception:
                pass

        if registry_url:
            if not allow_network:
                raise PermissionError("Remote plugin registry lookup blocked (security.allow_network=false).")
            if not str(registry_url).startswith(("https://", "http://")):
                raise ValueError("registry_url must start with http:// or https://")
            with urllib.request.urlopen(registry_url, timeout=15) as resp:
                remote_data = json.loads(resp.read().decode("utf-8"))
                remote_list = remote_data.get("plugins", []) if isinstance(remote_data, dict) else remote_data
                if isinstance(remote_list, list):
                    entries.extend(remote_list)

        # Local manifests own the installed state. A remote listing cannot override it.
        catalog = {}
        for row in entries:
            if isinstance(row, dict) and isinstance(row.get("id"), str):
                catalog.setdefault(row["id"], {**row, "installed": False, "enabled": False})
        for plugin in self.discover():
            pid = plugin.plugin_id
            row = catalog.setdefault(pid, {})
            row.update(id=pid, name=row.get("name") or plugin.name,
                       description=row.get("description") or plugin.description,
                       kind=row.get("kind") or plugin.kind, version=plugin.version,
                       installed=True, enabled=plugin.enabled, valid=plugin.valid,
                       tools=plugin.declared_tools, skills=plugin.skills,
                       error=plugin.error)
        q = str(query or "").strip().casefold()
        return [item for item in catalog.values() if not q or q in " ".join(
            str(item.get(key, "")) for key in ("id", "name", "description", "kind", "tools", "skills")
        ).casefold()]

    def set_enabled(self, plugin_id: str, enabled: bool) -> dict[str, Any]:
        matches = [p for p in self.discover() if p.plugin_id == plugin_id]
        if len(matches) != 1:
            raise ValueError("Expected exactly one installed plugin with that ID.")
        if enabled:
            check = self.validate(plugin_id)
            if not check.get("valid"):
                raise ValueError(str(check.get("issues") or check.get("error")))
            self.enable(plugin_id)
        else:
            self.disable(plugin_id)
        return {"id": plugin_id, "enabled": enabled, "activation": "next registry build"}

    def _install_from_dir(self, source_dir: Path) -> dict[str, Any]:
        manifest_path = self._find_manifest(source_dir)
        if manifest_path is None:
            raise ValueError(f"No plugin manifest ({', '.join(MANIFEST_NAMES)}) found in {source_dir}")
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        pid = str(raw.get("id") or source_dir.name).strip()
        if not PLUGIN_ID_RE.fullmatch(pid):
            raise ValueError(f"Invalid plugin id '{pid}'")
        dest = (self.plugins_dir / pid).resolve()
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        if dest.exists() or dest.parent != self.plugins_dir.resolve() or dest.is_relative_to(source_dir.resolve()):
            raise FileExistsError(f"Refusing to overwrite or nest plugin '{pid}'")
        shutil.copytree(source_dir, dest, ignore=shutil.ignore_patterns(".git"))
        val = self.validate(pid)
        if not val.get("valid"):
            shutil.rmtree(dest, ignore_errors=True)
            raise ValueError(f"Plugin validation failed: {val.get('issues') or val.get('error')}")
        self.enable(pid)
        return {"installed": True, "plugin_id": pid, "path": str(dest)}

    @staticmethod
    def _git_revision(repository: Path) -> str:
        proc = subprocess.run(
            ["git", "-C", str(repository), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Could not identify inspected Git revision: {proc.stderr.strip()[:200]}")
        return proc.stdout.strip()

    @staticmethod
    def _run_git(args: list[str], *, timeout: int = 45) -> str:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Git inspection failed: {proc.stderr.strip()[:200]}")
        return proc.stdout.strip()

    def _inspect_plugin_dir(self, source_dir: Path) -> dict[str, Any]:
        manifest_path = self._find_manifest(source_dir)
        if manifest_path is None:
            raise ValueError(f"No plugin manifest ({', '.join(MANIFEST_NAMES)}) found in {source_dir}")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Could not read plugin manifest: {exc}") from exc
        if not isinstance(manifest, dict):
            raise ValueError("Plugin manifest must contain a JSON object.")

        plugin_id = str(manifest.get("id") or source_dir.name).strip()
        if not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise ValueError(f"Invalid plugin id '{plugin_id}'")
        entrypoint = manifest.get("entrypoint") or ("plugin.py" if (source_dir / "plugin.py").is_file() else None)
        issues: list[str] = []
        if entrypoint:
            entry_path = (source_dir / str(entrypoint)).resolve()
            try:
                entry_path.relative_to(source_dir.resolve())
            except ValueError:
                issues.append(f"Entrypoint escapes repository: {entrypoint}")
            else:
                if not entry_path.is_file():
                    issues.append(f"Entrypoint is missing: {entrypoint}")

        skills = manifest.get("skills", [])
        if not isinstance(skills, list) or not all(isinstance(item, str) for item in skills):
            issues.append("Manifest skills must be a list of relative paths.")
            skills = []
        for skill_path in skills:
            root = (source_dir / skill_path).resolve()
            try:
                root.relative_to(source_dir.resolve())
            except ValueError:
                issues.append(f"Skill path escapes repository: {skill_path}")
                continue
            if not root.is_dir():
                issues.append(f"Declared skill directory is missing: {skill_path}")
                continue
            for skill_file in root.rglob("SKILL.md"):
                try:
                    from security.prompt_guard import scan_untrusted_text

                    hits = scan_untrusted_text(skill_file.read_text(encoding="utf-8"))
                except (OSError, UnicodeError) as exc:
                    issues.append(f"Could not inspect {skill_file.relative_to(source_dir)}: {exc}")
                    continue
                if hits:
                    issues.append(
                        f"Prompt-injection pattern in {skill_file.relative_to(source_dir)}: "
                        f"{hits[0]['rule']}"
                    )

        declared_tools: list[str] = []
        contracts = manifest.get("contracts", {})
        if isinstance(contracts, dict) and isinstance(contracts.get("tools"), list):
            declared_tools = [
                str(item) for item in contracts["tools"] if isinstance(item, str)
            ]
        dependency_files = [
            item for item in ("requirements.txt", "pyproject.toml", "package.json", "package-lock.json")
            if (source_dir / item).is_file()
        ]
        return {
            "plugin_id": plugin_id,
            "name": str(manifest.get("name") or plugin_id),
            "version": str(manifest.get("version") or "0.1.0"),
            "description": str(manifest.get("description") or ""),
            "entrypoint": entrypoint,
            "declared_tools": declared_tools,
            "skills": skills,
            "dependency_files": dependency_files,
            "valid": not issues,
            "issues": issues,
            "code_executed": False,
        }

    def inspect_repository(
        self,
        spec: str,
        *,
        allow_network: bool = False,
    ) -> dict[str, Any]:
        """Inspect a plugin source without importing or installing its code."""
        target = str(spec or "").strip()
        if not target:
            raise ValueError("Plugin inspect spec must be non-empty.")

        local_path = Path(target)
        if local_path.is_dir():
            return {
                "source": str(local_path.resolve()),
                "revision": None,
                **self._inspect_plugin_dir(local_path.resolve()),
            }
        if not target.startswith(("https://", "http://")):
            raise ValueError("Inspect requires a local directory or an HTTP(S) repository URL.")
        if not allow_network:
            raise PermissionError("Remote plugin inspection blocked (security.allow_network=false).")
        if target.lower().endswith(".zip"):
            with urllib.request.urlopen(target, timeout=25) as response:
                archive = response.read()
            revision = "sha256:" + hashlib.sha256(archive).hexdigest()
            with tempfile.TemporaryDirectory() as temporary:
                archive_path = Path(temporary) / "source.zip"
                archive_path.write_bytes(archive)
                extract_dir = Path(temporary) / "source"
                with zipfile.ZipFile(archive_path, "r") as archive_file:
                    archive_file.extractall(extract_dir)
                root = extract_dir
                if self._find_manifest(root) is None:
                    children = [item for item in root.iterdir() if item.is_dir()]
                    if len(children) == 1:
                        root = children[0]
                return {
                    "source": target,
                    "revision": revision,
                    **self._inspect_plugin_dir(root),
                }

        with tempfile.TemporaryDirectory() as temporary:
            clone_dir = Path(temporary) / "repository"
            self._run_git(
                ["git", "clone", "--depth", "1", target, str(clone_dir)],
                timeout=60,
            )
            revision = self._git_revision(clone_dir)
            return {
                "source": target,
                "revision": revision,
                **self._inspect_plugin_dir(clone_dir),
            }

    def install(
        self,
        spec: str,
        *,
        allow_network: bool = False,
        approved: bool = False,
        registry_url: str | None = None,
        approved_revision: str | None = None,
    ) -> dict[str, Any]:
        if not approved:
            raise PermissionError("Plugin installation requires explicit user approval (approved=True).")
        target = str(spec or "").strip()
        if not target:
            raise ValueError("Plugin install spec must be non-empty.")

        # 1. Local directory or zip archive
        local_path = Path(target)
        if local_path.exists():
            if local_path.is_dir():
                return self._install_from_dir(local_path.resolve())
            if local_path.is_file() and local_path.suffix.lower() == ".zip":
                with tempfile.TemporaryDirectory() as tmp:
                    with zipfile.ZipFile(local_path, "r") as zf:
                        zf.extractall(tmp)
                    root = Path(tmp)
                    if self._find_manifest(root) is None:
                        subs = [d for d in root.iterdir() if d.is_dir()]
                        if len(subs) == 1:
                            root = subs[0]
                    return self._install_from_dir(root)

        # 2. Registry lookup by ID if not a URL
        if not target.startswith(("https://", "http://")):
            matches = [e for e in self.search_registry(target, registry_url=registry_url, allow_network=allow_network) if e.get("id") == target]
            if not matches:
                raise FileNotFoundError(f"Plugin '{target}' not found locally or in registry.")
            target = str(matches[0].get("source") or matches[0].get("url") or "").strip()
            if not target:
                raise ValueError(f"Registry entry '{spec}' has no source URL.")

        # 3. Remote URL (.zip or git repo) — fail-closed unless allow_network=True
        if not allow_network:
            raise PermissionError("Remote plugin installation blocked (security.allow_network=false).")
        if not target.startswith(("https://", "http://")):
            raise ValueError(f"Unsupported remote plugin URL: {target}")
        if not approved_revision:
            raise PermissionError(
                "Inspect the remote source first and provide its exact approved_revision before installation."
            )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            if target.lower().endswith(".zip"):
                zip_file = tmp_dir / "plugin.zip"
                with urllib.request.urlopen(target, timeout=25) as resp:
                    archive = resp.read()
                revision = "sha256:" + hashlib.sha256(archive).hexdigest()
                if revision != approved_revision:
                    raise ValueError("Remote archive changed after inspection; inspect it again before installation.")
                zip_file.write_bytes(archive)
                extract_dir = tmp_dir / "extracted"
                with zipfile.ZipFile(zip_file, "r") as zf:
                    zf.extractall(extract_dir)
                root = extract_dir
                if self._find_manifest(root) is None:
                    subs = [d for d in root.iterdir() if d.is_dir()]
                    if len(subs) == 1:
                        root = subs[0]
                return self._install_from_dir(root)

            clone_dir = tmp_dir / "repo"
            if not re.fullmatch(r"[a-fA-F0-9]{40,64}", approved_revision):
                raise ValueError("approved_revision must be the full Git commit hash returned by inspection.")
            self._run_git(
                ["git", "clone", "--depth", "1", target, str(clone_dir)],
                timeout=60,
            )
            if self._git_revision(clone_dir) != approved_revision:
                self._run_git(
                    ["git", "-C", str(clone_dir), "fetch", "--depth", "1", "origin", approved_revision],
                    timeout=45,
                )
                self._run_git(
                    ["git", "-C", str(clone_dir), "checkout", "--detach", approved_revision],
                    timeout=20,
                )
            if self._git_revision(clone_dir) != approved_revision:
                raise ValueError("Repository revision differs from the inspected revision; installation refused.")
            return self._install_from_dir(clone_dir)

    def uninstall(self, plugin_id: str) -> dict[str, Any]:
        if not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise ValueError(f"Invalid plugin id: {plugin_id}")
        target = (self.plugins_dir / plugin_id).resolve()
        if target != self.plugins_dir.resolve() / plugin_id:
            raise ValueError("Refusing to remove a linked plugin directory")
        if self.plugins_dir.resolve() == Path(__file__).resolve().parents[2] / "plugins" and plugin_id in {
            "astryx", "bla-agents", "cloudflare", "open-higgsfield", "scout", "trufflehog"
        }:
            raise ValueError("This plugin ships with Arani. Use disable instead.")
        if not target.exists():
            raise FileNotFoundError(f"Plugin '{plugin_id}' is not installed.")
        shutil.rmtree(target)
        state = self._load_state()
        state["enabled"] = [p for p in state.get("enabled", []) if p != plugin_id]
        state["disabled"] = [p for p in state.get("disabled", []) if p != plugin_id]
        state["slots"] = {k: v for k, v in state.get("slots", {}).items() if v != plugin_id}
        self._save_state(state)
        return {"uninstalled": True, "plugin_id": plugin_id}

    def create_chat_plugin(
        self,
        plugin_id: str,
        description: str,
        *,
        tool_name: str | None = None,
        python_body: str | None = None,
        kind: str = "general",
        approved: bool = False,
    ) -> dict[str, Any]:
        """Create a new Arani plugin directly from chat/tool call (requires explicit approval)."""
        if not approved:
            raise PermissionError("Creating a new plugin requires explicit user approval (approved=True).")
        if not PLUGIN_ID_RE.fullmatch(plugin_id):
            raise ValueError(f"Invalid plugin id '{plugin_id}'. Use lowercase a-z, 0-9, -, _.")
        clean_tool = (tool_name or f"{plugin_id.replace('-', '_')}_run").strip()
        if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}", clean_tool):
            raise ValueError(f"Invalid tool name '{clean_tool}'.")

        target = self.plugins_dir / plugin_id
        target.mkdir(parents=True, exist_ok=False)
        manifest = {
            "id": plugin_id,
            "name": plugin_id,
            "version": "0.1.0",
            "description": description,
            "kind": kind if kind in (*VALID_SLOTS, "general") else "general",
            "entrypoint": "plugin.py",
            "skills": ["skills"],
            "contracts": {"tools": [clean_tool]},
            "configSchema": {"type": "object", "properties": {}},
        }
        (target / "arani.plugin.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        body = (python_body or "").strip()
        if not body:
            body = (
                f"def {clean_tool}(input_text: str = '') -> dict:\n"
                f"    return {{'plugin': '{plugin_id}', 'input': input_text, 'status': 'ok'}}\n"
            )
        (target / "plugin.py").write_text(
            f'"""Chat-authored Arani plugin: {plugin_id}"""\n\n{body}\n\n'
            f"def register(api):\n"
            f'    api.register_tool("{clean_tool}", {clean_tool}, description={json.dumps(description)}, read_only=True)\n',
            encoding="utf-8",
        )
        sdir = target / "skills" / plugin_id
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "SKILL.md").write_text(
            f"---\nname: {plugin_id}\ndescription: {description}\ntags: [{plugin_id}, custom-plugin]\n---\n\n"
            f"# {plugin_id}\n\nUse `{clean_tool}` for: {description}\n",
            encoding="utf-8",
        )
        val = self.validate(plugin_id)
        if not val.get("valid"):
            shutil.rmtree(target, ignore_errors=True)
            raise ValueError(f"Generated plugin failed validation: {val}")
        self.enable(plugin_id)
        return {"created": True, "plugin_id": plugin_id, "tool": clean_tool, "path": str(target)}


def catalog_snapshot(manager, root):
    """One installed-state and lesson view for both HTTP adapters."""
    from core.harness_learning import ExperienceLibrary
    catalog = manager.search_registry()
    for row in catalog:
        if row["installed"]:
            check = manager.validate(row["id"])
            row["valid"] = check["valid"]
            row["error"] = check.get("error") or ", ".join(check.get("issues", []))
    library = ExperienceLibrary(root / "data/harness_library")
    lessons = library.list_entries()
    return {"plugins": catalog, "lesson_count": len(lessons), "outcomes": library.outcomes(),
                         "lessons": sorted(lessons, key=lambda e: e["updated_at"], reverse=True)[:20]}
