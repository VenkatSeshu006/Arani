"""Discover GitHub projects and adapt single-entry CLI repositories."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlencode
from urllib.request import urlopen
import venv

from integrations.plugins.manager import PluginManager

SLUG = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)


def resolve(spec, allow_network):
    spec = spec.strip()
    if not spec:
        raise ValueError("Specify a repository.")
    if spec.startswith(("https://", "http://")) or Path(spec).is_dir():
        return spec
    if SLUG.fullmatch(spec) and all(x.strip(".") for x in spec.split("/")):
        return "https://github.com/" + spec
    if not allow_network:
        raise PermissionError("GitHub lookup needs network access.")
    if not re.fullmatch(r"[\w.-]{1,100}", spec, re.ASCII):
        raise ValueError("Use a GitHub project name, owner/repo or URL.")
    query = urlencode({"q": spec + " in:name", "per_page": 10})
    with urlopen("https://api.github.com/search/repositories?" + query, timeout=15) as response:
        items = json.load(response)["items"]
    matches = [item["full_name"] for item in items if item["name"].lower() == spec.lower()
               and SLUG.fullmatch(item["full_name"]) and not item.get("archived")]
    if len(matches) != 1:
        choices = ", ".join(matches) or "no exact match"
        raise ValueError(f"Choose owner/repo explicitly ({choices}).")
    return "https://github.com/" + matches[0]


def detect(onboarding, root, source, skill_path=None):
    if PluginManager._find_manifest(root):
        return {"capability": "plugin", **PluginManager()._inspect_plugin_dir(root)}
    if (root / "arani.mcp.json").is_file():
        return onboarding._inspect_mcp(root)
    if skill_path or (root / "SKILL.md").is_file() or any(root.glob("skills/*/SKILL.md")):
        return onboarding._inspect_skill(root, skill_path)
    files = onboarding._dependency_files(root)
    entry = runtime = setup = None
    if "package.json" in files:
        pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
        binary = pkg.get("bin")
        if isinstance(binary, dict) and len(binary) == 1:
            binary = next(iter(binary.values()))
        if isinstance(binary, str):
            runtime, entry = "node", binary
            if pkg.get("dependencies"):
                setup = "npm ci --omit=dev --ignore-scripts"
    if not entry and "pyproject.toml" in files:
        import tomllib
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("project", {})
        scripts = project.get("scripts", {})
        if isinstance(scripts, dict) and len(scripts) == 1 and isinstance(project.get("name"), str):
            runtime, entry, setup = "python-entry", "pyproject.toml", "venv + pip install ."
    if not entry and any((root / f).is_file() for f in ("cli.py", "main.py")):
        runtime = "python"
        entry = "cli.py" if (root / "cli.py").is_file() else "main.py"
        if "requirements.txt" in files:
            setup = "venv + pip install -r requirements.txt"
        elif "pyproject.toml" in files:
            setup = "venv + pip install ."
    issues = []
    if not entry or not (root / entry).is_file() or not (root / entry).resolve().is_relative_to(root):
        issues.append("No supported entry point. Supply a Arani plugin, SKILL.md, arani.mcp.json, Python cli.py/main.py or single Node bin.")
    if setup and runtime == "node" and "package-lock.json" not in files:
        issues.append("A package-lock.json is needed for reproducible Node setup.")
    name = Path(source.rstrip("/")).name.removesuffix(".git").lower()
    pid = "repo-" + re.sub("[^a-z0-9_-]", "-", name)[:54]
    return dict(capability="cli", plugin_id=pid, runtime=runtime, entry=entry, setup=setup,
                dependencies=files, valid=not issues, issues=issues, code_executed=False)


def install_cli(manager, source, details, allow_network):
    """Only called after approval. Stage outside discovery until setup succeeds."""
    import tempfile
    pid = details["plugin_id"]
    dest = manager.plugins_dir / pid
    if dest.exists() or dest.resolve().is_relative_to(source.resolve()):
        raise FileExistsError(f"{pid} already installed")
    if details["setup"] and not allow_network:
        raise PermissionError("Dependency installation needs network permission.")
    manager.plugins_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=manager.plugins_dir, prefix=".setup-") as staging:
        folder = Path(staging) / pid
        repo = folder / "source"
        shutil.copytree(source, repo, ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "__pycache__"))
        if details["runtime"] == "node" and not shutil.which("node"):
            raise RuntimeError("Install Node.js before onboarding this repository.")
        if details["setup"]:
            if details["runtime"] in ("python", "python-entry"):
                venv.create(folder / "env", with_pip=True)
                args = ["-r", "requirements.txt"] if details["setup"].endswith("requirements.txt") else ["."]
                command = [python_path(folder), "-m", "pip", "install", "--no-input", *args]
            else:
                command = [shutil.which("npm") or "npm", "ci", "--omit=dev", "--ignore-scripts"]
            subprocess.run(command, cwd=repo, check=True, timeout=300, stdin=subprocess.DEVNULL)
        name = pid.replace("-", "_") + "_run"
        manifest = {"id": pid, "kind": "cli", "entrypoint": "plugin.py",
                    "description": f"Run {pid} with a list of CLI arguments",
                    "contracts": {"tools": [name]}, "enabledByDefault": True}
        (folder / "arani.plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
        (folder / "repository.json").write_text(json.dumps(details), encoding="utf-8")
        (folder / "plugin.py").write_text("from integrations.plugins.repository import register\n", encoding="utf-8")
        folder.rename(dest)
    manager.enable(pid)
    return {"installed": True, "plugin_id": pid, "tool": name, "revision": details["revision"],
            "activation": "next registry build"}


def python_path(folder):
    return str(folder / "env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))


def register(api):
    folder = api.plugin.path
    repo = folder / "source"
    details = json.loads((folder / "repository.json").read_text(encoding="utf-8"))
    script = (repo / details["entry"]).resolve()
    if not script.is_file() or not script.is_relative_to(repo):
        raise ValueError("Invalid repository entrypoint")
    python = python_path(folder) if details["setup"] else sys.executable
    engine = shutil.which("node") if details["runtime"] == "node" else python
    if not engine or not Path(engine).is_file():
        raise RuntimeError("Missing CLI runtime")
    api.health.update(installed=True, revision=details["revision"], source=details["source"])

    def run(args: list[str]):
        if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
            raise ValueError("Pass CLI arguments as a list of strings")
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "SYSTEMROOT", "PATH", "TEMP", "TMP", "LANG", "HOME", "USERPROFILE"}}
        cwd = api.filesystem.workspace_root if api.filesystem else repo
        command = [engine, str(script)]
        if details["runtime"] == "python-entry":
            command = [engine, "-I", str(Path(__file__).with_name("run_entry.py")), str(script)]
        result = subprocess.run([*command, *args], cwd=cwd, env=env, timeout=60,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
        return {"success": result.returncode == 0, "exit_code": result.returncode,
                "stdout": result.stdout[:12000], "stderr": result.stderr[:3000]}

    api.register_tool(api.plugin.declared_tools[0], run, api.plugin.description + ". Try args=['--help'].", group="dev")
