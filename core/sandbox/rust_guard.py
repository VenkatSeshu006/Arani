"""Bridge for the optional standalone Rust `arani-guard` supervisor & text extractor."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any


def find_rust_guard(arani_root: str | Path | None = None) -> Path | None:
    """Locate the compiled `arani-guard` binary without building or downloading anything."""
    root = Path(arani_root) if arani_root else Path(__file__).resolve().parents[2]
    exe_name = "arani-guard.exe" if os.name == "nt" else "arani-guard"
    candidates = [
        root / "bin" / exe_name,
        root / "native" / "arani-guard" / "target" / "release" / exe_name,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which("arani-guard")
    return Path(found) if found else None


def rust_guard_status(arani_root: str | Path | None = None) -> dict[str, Any]:
    """Report whether the compiled Rust `arani-guard` binary is available."""
    binary = find_rust_guard(arani_root)
    return {
        "binary_available": binary is not None,
        "path": str(binary) if binary is not None else None,
    }


def run_in_rust_guard(
    command: list[str],
    *,
    cwd: str | Path | None = None,
    timeout: int = 30,
    arani_root: str | Path | None = None,
) -> dict[str, Any]:
    """Execute a command under the Rust Windows Job Object supervisor when compiled."""
    if not command:
        raise ValueError("command must be a non-empty list.")
    binary = find_rust_guard(arani_root)
    if binary is None:
        return {
            "available": False,
            "returncode": 127,
            "stdout": "",
            "stderr": "arani-guard binary not compiled.",
            "timed_out": False,
            "job_isolated": False,
        }
    bounded = min(max(int(timeout or 30), 1), 300)
    proc = subprocess.run(
        [str(binary), "run", "--timeout", str(bounded), "--", *command],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=bounded + 5,
        check=False,
    )
    try:
        payload = json.loads((proc.stdout or "").strip() or "{}")
    except json.JSONDecodeError:
        payload = {}
    return {
        "available": True,
        "returncode": int(payload.get("returncode", proc.returncode)),
        "stdout": str(payload.get("stdout", "")),
        "stderr": str(payload.get("stderr", proc.stderr or "")),
        "timed_out": bool(payload.get("timed_out", False)),
        "job_isolated": bool(payload.get("job_isolated", False)),
    }


def extract_text_with_rust_guard(
    html: str,
    *,
    arani_root: str | Path | None = None,
) -> str | None:
    """Fast linear HTML-to-text extraction via `arani-guard` when compiled, else None."""
    binary = find_rust_guard(arani_root)
    if binary is None:
        return None
    try:
        proc = subprocess.run(
            [str(binary), "extract-text"],
            input=html,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        if proc.returncode != 0:
            return None
        payload = json.loads((proc.stdout or "").strip() or "{}")
        text = payload.get("text")
        return str(text) if isinstance(text, str) else None
    except Exception:
        return None
