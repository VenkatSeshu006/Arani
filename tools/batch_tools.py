"""Workspace-contained batch Python runner and deterministic multi-tool pipeline."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any

SAFE_IMPORT_MODULES = frozenset({
    "bisect",
    "collections",
    "copy",
    "csv",
    "dataclasses",
    "datetime",
    "decimal",
    "difflib",
    "enum",
    "fractions",
    "functools",
    "hashlib",
    "heapq",
    "html",
    "io",
    "itertools",
    "json",
    "math",
    "operator",
    "pathlib",
    "re",
    "statistics",
    "string",
    "textwrap",
    "typing",
    "uuid",
    "xml",
})

BLOCKED_CALLS = frozenset({
    "__import__",
    "breakpoint",
    "compile",
    "delattr",
    "eval",
    "exec",
    "getattr",
    "globals",
    "input",
    "locals",
    "setattr",
    "vars",
})

BLOCKED_ATTRS = frozenset({
    "__builtins__",
    "__class__",
    "__code__",
    "__dict__",
    "__globals__",
    "__import__",
    "__mro__",
    "__subclasses__",
})

PIPELINE_FORBIDDEN_TOOLS = frozenset({
    "run_tool_pipeline",
    "execute_workspace_python",
    "safe_write_arani_source",
    "validate_arani_source_candidate",
    "run_arani_pytest",
    "launch_application",
    "close_application",
    "mouse_move",
    "mouse_click",
    "mouse_drag",
    "keyboard_type",
    "keyboard_press",
    "keyboard_hotkey",
})


class WorkspaceBatchRunner:
    """Safely execute bounded Python batch scripts strictly inside a workspace directory."""

    MAX_SCRIPT_CHARS = 16_000
    MAX_OUTPUT_CHARS = 12_000

    def __init__(self, filesystem, enabled: bool = True, timeout_seconds: int = 15):
        self.fs = filesystem
        self.enabled = bool(enabled)
        self.timeout_seconds = max(2, min(int(timeout_seconds), 30))

    @classmethod
    def validate_script(cls, script: str) -> None:
        if not isinstance(script, str) or not script.strip():
            raise ValueError("script must be a non-empty Python string.")
        if len(script) > cls.MAX_SCRIPT_CHARS:
            raise ValueError(f"script exceeds max length of {cls.MAX_SCRIPT_CHARS} characters.")
        try:
            tree = ast.parse(script)
        except SyntaxError as exc:
            raise ValueError(f"Python syntax error on line {exc.lineno}: {exc.msg}") from exc

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0]
                    if root not in SAFE_IMPORT_MODULES:
                        raise ValueError(f"Import '{alias.name}' is not allowed in workspace batch Python.")
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").split(".", 1)[0]
                if not mod or mod not in SAFE_IMPORT_MODULES:
                    raise ValueError(f"Import from '{node.module}' is not allowed in workspace batch Python.")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in BLOCKED_CALLS:
                    raise ValueError(f"Call to '{node.func.id}()' is blocked in workspace batch Python.")
            elif isinstance(node, ast.Attribute):
                if node.attr in BLOCKED_ATTRS:
                    raise ValueError(f"Access to '{node.attr}' is blocked in workspace batch Python.")

    def execute_workspace_python(
        self,
        script: str,
        relative_path: str = ".",
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Run a validated Python batch script confined to a directory inside workspace/projects."""
        if not self.enabled:
            return {"success": False, "error": "Python execution is disabled in config.yaml."}

        self.validate_script(script)
        target_dir = self.fs._resolve(relative_path)
        if not target_dir.exists() or not target_dir.is_dir():
            raise NotADirectoryError(relative_path)

        timeout = self.timeout_seconds if timeout_seconds is None else max(2, min(int(timeout_seconds), 30))
        blocked_runtime = json.dumps([
            "asyncio", "ctypes", "ftplib", "http", "importlib", "multiprocessing",
            "pty", "requests", "shutil", "smtplib", "socket", "subprocess",
            "telnetlib", "urllib", "webbrowser", "winreg",
        ])
        root_str = str(self.fs.workspace_root.resolve())

        harness = (
            "import builtins, pathlib\n"
            f"_BLOCKED_MODS = frozenset({blocked_runtime})\n"
            f"_WS_ROOT = pathlib.Path({root_str!r}).resolve()\n"
            "_REAL_IMPORT = builtins.__import__\n"
            "_REAL_OPEN = builtins.open\n"
            "def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):\n"
            "    root = (name or '').split('.', 1)[0]\n"
            "    if root in _BLOCKED_MODS:\n"
            "        raise ImportError(f'Blocked module: {name}')\n"
            "    return _REAL_IMPORT(name, globals, locals, fromlist, level)\n"
            "def _guarded_open(file, mode='r', *args, **kwargs):\n"
            "    if isinstance(file, int):\n"
            "        raise PermissionError('Raw file descriptors are blocked')\n"
            "    resolved = pathlib.Path(file).resolve()\n"
            "    try:\n"
            "        resolved.relative_to(_WS_ROOT)\n"
            "    except ValueError as exc:\n"
            "        raise PermissionError(f'Path escapes workspace: {file}') from exc\n"
            "    return _REAL_OPEN(resolved, mode, *args, **kwargs)\n"
            "builtins.__import__ = _guarded_import\n"
            "builtins.open = _guarded_open\n"
        )
        full_source = harness + "\n" + script

        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PYTHONIOENCODING"}
        }
        clean_env["PYTHONIOENCODING"] = "utf-8"

        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                suffix=".py",
                encoding="utf-8",
                dir=str(target_dir),
                delete=False,
            ) as tmp:
                tmp.write(full_source)
                temp_path = Path(tmp.name)

            proc = subprocess.run(
                [sys.executable, "-I", str(temp_path)],
                cwd=str(target_dir),
                env=clean_env,
                shell=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
            return {
                "success": proc.returncode == 0,
                "exit_code": proc.returncode,
                "cwd": target_dir.relative_to(self.fs.workspace_root).as_posix() if target_dir != self.fs.workspace_root else ".",
                "stdout": (proc.stdout or "")[: self.MAX_OUTPUT_CHARS],
                "stderr": (proc.stderr or "")[: self.MAX_OUTPUT_CHARS],
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "exit_code": -1,
                "stdout": "",
                "stderr": f"Batch Python execution timed out after {timeout}s.",
            }
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except Exception:
                    pass


class ToolPipelineRunner:
    """Execute a short deterministic sequence of registered tools in a single agent turn."""

    MAX_STEPS = 8

    def __init__(self, registry):
        self.registry = registry

    def run_tool_pipeline(
        self,
        steps: list[dict[str, Any]],
        stop_on_error: bool = True,
    ) -> dict[str, Any]:
        """Run up to 8 tool calls sequentially and return all structured step outputs."""
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps must be a non-empty list of {'tool': ..., 'arguments': ...}.")
        if len(steps) > self.MAX_STEPS:
            raise ValueError(f"Pipeline supports at most {self.MAX_STEPS} steps per call.")

        results: list[dict[str, Any]] = []
        succeeded = 0
        for idx, step in enumerate(steps, 1):
            if not isinstance(step, dict):
                raise ValueError(f"Step {idx} must be an object.")
            tool_name = str(step.get("tool") or "").strip()
            arguments = step.get("arguments") or {}
            if not tool_name or not isinstance(arguments, dict):
                raise ValueError(f"Step {idx} must specify 'tool' and dict 'arguments'.")
            if tool_name in PIPELINE_FORBIDDEN_TOOLS:
                raise PermissionError(f"Tool '{tool_name}' is not allowed inside run_tool_pipeline.")
            try:
                out = self.registry.execute(tool_name, arguments)
                succeeded += 1
                results.append({"step": idx, "tool": tool_name, "status": "success", "result": out})
            except Exception as exc:
                results.append({"step": idx, "tool": tool_name, "status": "error", "error": str(exc)})
                if stop_on_error:
                    return {
                        "success": False,
                        "completed_steps": len(results),
                        "succeeded": succeeded,
                        "results": results,
                    }

        return {
            "success": succeeded == len(steps),
            "completed_steps": len(results),
            "succeeded": succeeded,
            "results": results,
        }
