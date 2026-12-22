"""BLA (bla-agents) read-only defense audit wrappers for Arani."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any


class BLATools:
    """Run workspace-contained BLA security audits using the local bla-agents CLI."""

    def __init__(self, filesystem):
        self.fs = filesystem

    @staticmethod
    def _find_bla() -> str | None:
        local_cmd = Path(__file__).resolve().parents[2] / "integrations" / "bla-agents" / "node_modules" / ".bin" / "bla-agents.cmd"
        if local_cmd.is_file():
            return str(local_cmd)
        return shutil.which("bla-agents") or shutil.which("bla")

    def _run_bla(self, subcommand: str, relative_path: str = ".") -> dict[str, Any]:
        target = self.fs._resolve(relative_path or ".")
        if not target.exists():
            raise FileNotFoundError(relative_path)
        exe = self._find_bla()
        if not exe:
            return {"success": False, "error": "bla-agents CLI is not installed."}
        proc = subprocess.run(
            [exe, subcommand, str(target), "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            check=False,
        )
        stdout = (proc.stdout or "").strip()
        try:
            parsed = json.loads(stdout) if stdout.startswith(("{", "[")) else {"raw": stdout[:4000]}
        except json.JSONDecodeError:
            parsed = {"raw": stdout[:4000]}
        return {
            "success": proc.returncode == 0,
            "command": subcommand,
            "target": relative_path,
            "result": parsed,
            "stderr": (proc.stderr or "").strip()[:500],
        }

    def bla_audit(self, relative_path: str = ".") -> dict[str, Any]:
        """Run a read-only BLA REA exposure audit on a workspace path."""
        return self._run_bla("audit", relative_path)

    def bla_inspect_release(self, relative_path: str = ".") -> dict[str, Any]:
        """Run a read-only BLA source-map and symbol exposure inspection on a workspace path."""
        return self._run_bla("inspect-release", relative_path)
