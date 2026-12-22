"""Astryx (@astryxdesign/cli) design system wrapper for Arani."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

ALLOWED_SUBCOMMANDS = frozenset({
    "search",
    "component",
    "hook",
    "docs",
    "template",
    "build",
    "theme",
    "tokens",
    "manifest",
    "init",
    "doctor",
    "swizzle",
})


class AstryxTools:
    """Run workspace-contained Astryx CLI commands using the local @astryxdesign/cli install."""

    def __init__(self, filesystem):
        self.fs = filesystem

    @staticmethod
    def _find_astryx() -> str | None:
        local_cmd = (
            Path(__file__).resolve().parents[2]
            / "integrations"
            / "astryx-cli"
            / "node_modules"
            / ".bin"
            / "astryx.cmd"
        )
        if local_cmd.is_file():
            return str(local_cmd)
        return shutil.which("astryx")

    def astryx_cli(
        self,
        command: str,
        args: list[str] | None = None,
        relative_path: str = ".",
        json_output: bool = True,
    ) -> dict[str, Any]:
        """Run an Astryx design-system CLI subcommand in a workspace directory."""
        subcommand = str(command or "").strip().lower()
        if subcommand not in ALLOWED_SUBCOMMANDS:
            raise ValueError(
                f"Unsupported Astryx command {command!r}; allowed: {sorted(ALLOWED_SUBCOMMANDS)}"
            )

        target = self.fs._resolve(relative_path or ".")
        if not target.exists():
            raise FileNotFoundError(relative_path)

        exe = self._find_astryx()
        if not exe:
            return {"success": False, "error": "@astryxdesign/cli is not installed."}

        cmd = [exe, subcommand, *(str(a) for a in (args or []))]
        if json_output and subcommand != "init" and "--json" not in cmd:
            cmd.append("--json")

        proc = subprocess.run(
            cmd,
            cwd=str(target),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            check=False,
        )
        stdout = (proc.stdout or "").strip()
        try:
            parsed = json.loads(stdout) if stdout.startswith(("{", "[")) else {"raw": stdout[:8000]}
        except json.JSONDecodeError:
            parsed = {"raw": stdout[:8000]}
        return {
            "success": proc.returncode == 0,
            "command": subcommand,
            "target": relative_path,
            "result": parsed,
            "stderr": (proc.stderr or "").strip()[:500],
        }
