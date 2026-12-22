"""Install selected optional runtimes without copying account data or changing policy."""
import argparse
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1] / "integrations"
REPOS = {
    "Scout": ("kiryano/Scout", "183868d4fe4b9800d649d814ad8685750cc5637d"),
    "open-higgsfield": ("wide-trace/open-higgsfield", "b16a0efe4d7e2707b56f8ccb02387fd2a9d2eddf"),
}
PACKAGES = {"astryx-cli": "@astryxdesign/cli@0.7.17", "bla-agents": "bla-agents@3.7.0"}


def install(name):
    folder = ROOT / name
    if folder.is_symlink() or folder.resolve().parent != ROOT.resolve():
        raise ValueError("Unexpected integration directory")
    folder.mkdir(parents=True, exist_ok=True)

    def run(command, *args):
        executable = shutil.which(command)
        if not executable:
            raise RuntimeError(f"Install {command} first")
        return subprocess.run([executable, *args], cwd=folder, check=True,
                              stdout=subprocess.PIPE, text=True).stdout.strip()

    if name in REPOS:
        slug, revision = REPOS[name]
        url = f"https://github.com/{slug}.git"
        if not any(folder.iterdir()):
            run("git", "init", "-q")
            run("git", "remote", "add", "origin", url)
            run("git", "fetch", "--depth=1", url, revision)
            run("git", "checkout", "--detach", revision)
        if (not (folder / ".git").is_dir() or run("git", "rev-parse", "HEAD") != revision
                or run("git", "status", "--porcelain", "--untracked-files=no")):
            raise RuntimeError(f"Existing checkout differs from {revision}. Preserve it and review manually.")
    if name == "Scout":
        python = folder / ".venv/Scripts/python.exe"
        if not python.exists():
            run("uv", "venv", "--python", "3.13", ".venv")
        run("uv", "pip", "install", "--python", str(python), "-r", "requirements.txt")
        run(str(python), "-c", "from app import scrapers; assert callable(scrapers.scrape_github)")
    elif name == "open-higgsfield":
        if not all((folder / "node_modules" / dep).is_file() for dep in ("next/dist/bin/next", "typescript/lib/typescript.js")):
            method = "ci" if (folder / "package-lock.json").exists() else "install"
            run("npm", method, "--ignore-scripts", "--no-audit", "--no-fund")
        run("node", "-e", "require.resolve('typescript'); require.resolve('next')")
    else:
        if not (folder / "package.json").exists():
            (folder / "package.json").write_text('{"private":true}', encoding="utf8")
        run("npm", "install", "--save-exact", "--ignore-scripts", "--no-audit", "--no-fund", PACKAGES[name])
        cmd = "astryx" if name == "astryx-cli" else name
        if not (folder / "node_modules/.bin" / (cmd + ".cmd")).is_file():
            raise RuntimeError(f"Missing {cmd} launcher")
    print(f"{name} installed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="+", choices=[*REPOS, *PACKAGES])
    for selected in dict.fromkeys(parser.parse_args().names):
        install(selected)
