"""TruffleHog secret-scanning wrapper for Arani (workspace-contained, raw secrets redacted)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any


class TruffleHogTools:
    """Scan workspace files for leaked credentials without exposing raw secret values."""

    def __init__(self, filesystem):
        self.fs = filesystem

    @staticmethod
    def _find_trufflehog() -> str | None:
        local_exe = Path(__file__).resolve().parents[2] / "bin" / "trufflehog.exe"
        if local_exe.is_file():
            return str(local_exe)
        return shutil.which("trufflehog")

    @staticmethod
    def _redact(value: str) -> str:
        text = str(value or "")
        if len(text) <= 6:
            return "***"
        return f"{text[:3]}***{text[-2:]}"

    def trufflehog_scan(self, relative_path: str = ".", verify: bool = False) -> dict[str, Any]:
        """Scan a workspace file or directory for leaked credentials."""
        target = self.fs._resolve(relative_path or ".")
        if not target.exists():
            raise FileNotFoundError(relative_path)
        exe = self._find_trufflehog()
        if not exe:
            return {"success": False, "error": "trufflehog binary not found."}

        cmd = [exe, "filesystem", str(target), "--json", "--no-update"]
        if not verify:
            cmd.append("--no-verification")

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        findings: list[dict[str, Any]] = []
        for line in (proc.stdout or "").splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            fs_meta = ((item.get("SourceMetadata") or {}).get("Data") or {}).get("Filesystem") or {}
            findings.append({
                "detector": item.get("DetectorName", "unknown"),
                "verified": bool(item.get("Verified", False)),
                "file": fs_meta.get("file", ""),
                "line": fs_meta.get("line"),
                "redacted_match": self._redact(item.get("Raw", "")),
            })

        return {
            "success": proc.returncode == 0,
            "target": relative_path,
            "finding_count": len(findings),
            "findings": findings[:50],
            "stderr": (proc.stderr or "").strip()[:400],
        }
