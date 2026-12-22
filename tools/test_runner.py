"""
Arani Controlled Pytest Runner.

Runs a fixed pytest invocation from within Arani's configured workspace.
This is a bounded test runner, not an operating-system sandbox: pytest executes
project code with the current user's permissions.
"""

from __future__ import annotations

import os
import subprocess
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Protocol


def pytest_passed(output, *, require_exit=False):
    """Use only runner headers. Test stdout may contain arbitrary status text."""
    if not isinstance(output, str):
        return False
    lines = output.replace("\\n", "\n").splitlines()
    if not lines or lines[0] != "PYTEST STATUS: PASSED":
        return False
    if len(lines) > 1 and lines[1].startswith("Exit code:"):
        return lines[1] == "Exit code: 0"
    return not require_exit


class CancellationSignal(Protocol):
    def is_set(self) -> bool: ...


class TestRunnerError(Exception):
    """Raised for invalid or disallowed test-runner requests."""

    __test__ = False  # Prevent pytest from mistaking this exception for a test class.


class AraniTestRunner:
    def __init__(
        self,
        workspace_root: str | Path,
        enabled: bool = True,
        timeout_seconds: int = 30,
        max_output_bytes: int = 12000,
    ):
        self.workspace_root = Path(workspace_root).expanduser().resolve()
        self.enabled = bool(enabled)
        self.timeout_seconds = max(1, min(int(timeout_seconds), 30))
        self.max_output_bytes = max(1000, min(int(max_output_bytes), 24000))
        self.workspace_root.mkdir(parents=True, exist_ok=True)

    def _resolve_inside_workspace(self, relative_path: str) -> Path:
        try:
            candidate = (self.workspace_root / relative_path).resolve()
            candidate.relative_to(self.workspace_root)
        except (ValueError, OSError, RuntimeError):
            raise TestRunnerError("Access denied: test path is outside Arani's workspace.")
        return candidate

    @staticmethod
    def _drain_stream(stream, storage: bytearray, cap: int) -> None:
        """Drain a pipe to avoid blocking, retaining only a bounded amount."""
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                remaining = cap - len(storage)
                if remaining > 0:
                    storage.extend(chunk[:remaining])
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def run_pytest(
        self,
        relative_path: str = ".",
        test_path: str = "tests",
        cancel_event: CancellationSignal | None = None,
    ) -> str:
        """Execute pytest using a fixed command and validated workspace paths."""
        if not self.enabled:
            return "TEST RUN BLOCKED: pytest execution is disabled in Arani configuration."

        project_dir = self._resolve_inside_workspace(relative_path)
        if not project_dir.exists() or not project_dir.is_dir():
            raise TestRunnerError("Project directory does not exist or is not a directory.")

        target = self._resolve_inside_workspace(str(Path(relative_path) / test_path))
        if not target.exists():
            raise TestRunnerError(f"Test target does not exist: {test_path}")
        if not target.is_file() and not target.is_dir():
            raise TestRunnerError("Test target must be a file or directory.")

        # Only pytest and a single validated target are allowed. No user-supplied
        # command, shell, flags, environment injection, or arbitrary executable.
        # Invoke pytest through the project manager so subprocesses resolve the same locked env.
        project_root = Path(__file__).resolve().parents[1]
        command = ["uv", "run", "--locked", "--no-sync", "--project", str(project_root), "--", "python", "-m", "pytest", "-q", str(target)]

        # Avoid inheriting Python path/config injection from the parent shell.
        allowed_env_keys = {
            "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE",
            "HOMEDRIVE", "HOMEPATH", "PATHEXT", "COMSPEC",
        }
        env = {key: value for key, value in os.environ.items() if key in allowed_env_keys}
        env["UV_CACHE_DIR"] = os.environ.get("UV_CACHE_DIR") or str(
            Path(os.environ.get("TEMP") or os.environ.get("TMP") or project_root) / "arani-uv-cache"
        )
        # Temporary source checkouts must use the running Arani virtual environment.
        if sys.prefix != sys.base_prefix:
            env["UV_PROJECT_ENVIRONMENT"] = sys.prefix
        env["PYTHONNOUSERSITE"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"

        stdout_buffer = bytearray()
        stderr_buffer = bytearray()
        started = time.monotonic()

        creation_kwargs = {}
        if os.name == "nt":
            creation_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            creation_kwargs["start_new_session"] = True

        if os.name == "nt" and not shutil.which(command[0]):
            raise TestRunnerError("UV executable was not found on PATH; install UV to run project tests.")

        process = subprocess.Popen(
            command,
            cwd=str(project_dir),
            env=env,
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **creation_kwargs,
        )

        out_thread = threading.Thread(
            target=self._drain_stream,
            args=(process.stdout, stdout_buffer, self.max_output_bytes),
            daemon=True,
        )
        err_thread = threading.Thread(
            target=self._drain_stream,
            args=(process.stderr, stderr_buffer, self.max_output_bytes),
            daemon=True,
        )
        out_thread.start()
        err_thread.start()

        timed_out = False
        cancelled = False
        deadline = started + self.timeout_seconds
        while True:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                process.kill()
                process.wait()
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                process.kill()
                process.wait()
                break
            try:
                process.wait(timeout=min(0.1, remaining))
                break
            except subprocess.TimeoutExpired:
                continue

        out_thread.join(timeout=2)
        err_thread.join(timeout=2)
        duration = time.monotonic() - started

        stdout_text = stdout_buffer.decode("utf-8", errors="replace")
        stderr_text = stderr_buffer.decode("utf-8", errors="replace")

        if cancelled:
            status = "CANCELLED"
        elif timed_out:
            status = "TIMEOUT"
        elif process.returncode == 0:
            status = "PASSED"
        else:
            status = "FAILED"

        output = [
            f"PYTEST STATUS: {status}",
            f"Exit code: {process.returncode}",
            f"Duration: {duration:.2f}s",
            f"Working directory: {project_dir}",
            f"Test target: {target}",
            "",
            "STDOUT:",
            stdout_text or "(empty)",
            "",
            "STDERR:",
            stderr_text or "(empty)",
        ]

        if len(stdout_buffer) >= self.max_output_bytes:
            output.append(f"\n[stdout truncated at {self.max_output_bytes} bytes]")
        if len(stderr_buffer) >= self.max_output_bytes:
            output.append(f"\n[stderr truncated at {self.max_output_bytes} bytes]")

        output.append(
            "\nSecurity note: pytest runs project code with the current user's "
            "permissions. This tool limits command construction and workspace paths, "
            "but does not provide OS sandbox isolation or enforce network denial."
        )

        return "\n".join(output)
