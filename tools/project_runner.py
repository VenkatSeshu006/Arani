"""Bounded, non-shell multi-stack verification runners for workspace projects."""

from __future__ import annotations

import os
from pathlib import Path
import py_compile
import shutil
import subprocess


class WorkspaceProjectRunner:
    """Run fixed syntax, typecheck, lint, and build checks strictly inside workspace/projects."""

    NODE_CHECKS = {
        "build": ["run", "build"],
        "test": ["test"],
        "lint": ["run", "lint"],
        "typecheck": ["exec", "tsc", "--noEmit"],
    }

    def __init__(self, filesystem, timeout_seconds: int = 45, max_output_bytes: int = 12_000):
        self.fs = filesystem
        self.timeout_seconds = max(5, min(int(timeout_seconds), 90))
        self.max_output_bytes = max(1000, min(int(max_output_bytes), 24_000))

    def check_python_syntax(self, relative_path: str = ".") -> dict:
        """Compile-check all Python files in a workspace project without executing them."""
        root = self.fs._resolve(relative_path)
        if not root.exists():
            raise FileNotFoundError(relative_path)
        files = [root] if root.is_file() else sorted(root.rglob("*.py"))
        checked = 0
        errors = []
        for fpath in files[:500]:
            if any(p in {".venv", "venv", "__pycache__", ".git", "node_modules"} for p in fpath.parts):
                continue
            checked += 1
            try:
                py_compile.compile(str(fpath), doraise=True)
            except py_compile.PyCompileError as exc:
                errors.append({"file": fpath.relative_to(self.fs.workspace_root).as_posix(), "error": str(exc)})
        return {
            "success": not errors,
            "checked_files": checked,
            "error_count": len(errors),
            "errors": errors[:20],
        }

    def run_node_check(self, relative_path: str = ".", check: str = "build") -> dict:
        """Run a fixed npm build/test/lint/typecheck command inside a workspace Node project."""
        op = (check or "").strip().lower()
        if op not in self.NODE_CHECKS:
            raise ValueError(f"check must be one of: {', '.join(sorted(self.NODE_CHECKS))}")
        project_dir = self.fs._resolve(relative_path)
        if not project_dir.is_dir():
            raise NotADirectoryError(relative_path)
        if not (project_dir / "package.json").is_file():
            raise FileNotFoundError(f"No package.json found in {relative_path}")

        npm_bin = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm_bin:
            raise RuntimeError("npm executable was not found on PATH.")

        command = [npm_bin, *self.NODE_CHECKS[op]]
        env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "ProgramFiles"}
        }
        try:
            proc = subprocess.run(
                command,
                cwd=str(project_dir),
                env=env,
                shell=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
                check=False,
            )
            return {
                "success": proc.returncode == 0,
                "check": op,
                "exit_code": proc.returncode,
                "stdout": (proc.stdout or "")[: self.max_output_bytes],
                "stderr": (proc.stderr or "")[: self.max_output_bytes],
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "check": op,
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Node check '{op}' timed out after {self.timeout_seconds}s.",
            }
