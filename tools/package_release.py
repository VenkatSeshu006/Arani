"""Bundle reviewed source paths and a freshly built desktop for installation with uv."""
from pathlib import Path
import json
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def desktop_files(dist):
    manifest = json.loads((dist / ".vite/manifest.json").read_text(encoding="utf8"))
    html = (dist / "index.html").read_text(encoding="utf8")
    entry = manifest["index.html"]
    if any(f'"/{name}"' not in html for name in [entry["file"], *entry.get("css", [])]):
        raise ValueError("Desktop entry does not match Vite manifest")
    names = {"index.html", "arani-mark.svg", "favicon.svg", "icons.svg"}
    for chunk in manifest.values():
        for ref in chunk.get("imports", []) + chunk.get("dynamicImports", []):
            if ref not in manifest:
                raise ValueError("Missing Vite chunk reference")
        names.update([chunk["file"], *chunk.get("css", []), *chunk.get("assets", [])])
    for name in names:
        path = dist / name
        if (not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(dist.resolve())
                or ".." in Path(name).parts or Path(name).is_absolute()):
            raise ValueError(f"Missing or invalid desktop asset: {name}")
        yield path


def build(output):
    dist = ROOT / "desktop/dist"
    if not (dist / "index.html").is_file():
        raise FileNotFoundError("Build desktop first")
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
    # Resolve tracked paths through a pending local rename without packaging arbitrary untracked files.
    paths = [name if (ROOT / name).is_file() else
             name.replace("Forge", "Arani").replace("forge", "arani").replace("FORGE", "ARANI")
             for name in paths]
    included = set("agents api core desktop integrations memory models plugins security skills src templates tools ui tests".split())
    files = [ROOT / name for name in paths if name and (
        name.split("/")[0] in included or name in {
            "LICENSE", "THIRD_PARTY_NOTICES.md", "config.yaml", "pyproject.toml", "uv.lock", "README.md", "arani.py",
            "run_api.py", "arani_mcp_serve.py", "Arani.ps1", "Install-Arani-Command.ps1",
            "Start-Arani.ps1", "Start-Arani-UI.ps1", "Stop-Arani-UI.ps1", "Setup-Arani-DualModels.ps1", "pytest.ini", ".python-version"})]
    # Include only reviewed additions until the working tree is committed.
    files.extend(ROOT / name for name in (
        "core/task_critic.py", "tools/document_design.py", "tools/harness_report.py",
        "tools/foundry_soak.py", "tools/benchmark_comparison.py", "tests/test_autonomous_work.py",
        "tests/test_document_design.py", "tests/test_requested_improvements.py",
        "tests/acceptance/harness_heldout.py", "tests/acceptance/render_office.py",
        "tests/acceptance/prepare_windows_guest.py",
        "skills/library/code-maintenance/SKILL.md",
        "skills/library/data-analyst/SKILL.md",
        "skills/library/document-writer/SKILL.md",
        "skills/library/presentation-builder/SKILL.md",
        "skills/library/workflow-automation/SKILL.md",
        "skills/library/workspace-organizer/SKILL.md",

    ))
    files = [path for path in files if not path.is_relative_to(dist)]
    files.extend(desktop_files(dist))
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as package:
        for path in sorted(set(files)):
            name = path.relative_to(ROOT).as_posix()
            if name.startswith("memory/") and path.suffix != ".py":
                continue
            if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
                continue
            if path.name.startswith(".env") or path.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".pem", ".key"}:
                continue
            if name == "config.yaml":
                config = subprocess.check_output(["git", "show", "HEAD:config.yaml"], cwd=ROOT)
                package.writestr(name, config.replace(b"Forge", b"Arani").replace(b"forge", b"arani").replace(
                    b"FORGE_", b"ARANI_").replace(b"C:/AI-Lab/Arani/", b"./"))
            else:
                package.write(path, name)
    with zipfile.ZipFile(output) as package:
        names = set(package.namelist())
        if "requirements.txt" in names:
            raise ValueError("Legacy requirements.txt must not be included; use pyproject.toml and uv.lock")
        if not {"arani.py", "src/arani/__init__.py", "core/task_critic.py",
                "tools/document_design.py", "tools/harness_report.py", "tools/arani_tools.py", "desktop/dist/index.html", "pyproject.toml", "uv.lock", ".python-version"} <= names:
            raise ValueError("Incomplete Arani package")
        if package.testzip():
            raise ValueError("Archive integrity check failed")


def build_wheel(archive):
    """Stage only the reviewed portable release under the installed launcher."""
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        with zipfile.ZipFile(archive) as package:
            for name in ("pyproject.toml", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "src/arani/__init__.py"):
                package.extract(name, stage)
            package.extractall(stage / "src/arani/_app")
        subprocess.run(["uv", "build", "--wheel", "--out-dir", str(archive.resolve().parent)],
                       cwd=stage, check=True)
        import tomllib
        project = tomllib.loads((stage / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        wheel = archive.parent / f"arani-{project['version']}-py3-none-any.whl"
        with zipfile.ZipFile(wheel) as built:
            required = {"arani.py", "config.yaml", "core/gateway.py", "desktop/dist/index.html", "uv.lock"}
            if not all("arani/_app/" + name in built.namelist() for name in required):
                raise ValueError("Incomplete application wheel")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--wheel", action="store_true", help="Also build the standalone application wheel")
    args = parser.parse_args()
    build(args.archive)
    if args.wheel:
        build_wheel(args.archive)
