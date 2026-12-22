"""Isolated read-only case workspace preparation for verified work."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
from typing import Any

from core.verification.source_check import extract_source_pages, resolve_case_path


SUPPORTED_CASE_SUFFIXES = {".txt", ".md", ".csv", ".json", ".log", ".pdf", ".docx"}


def prepare_case_workspace(
    case_name: str,
    case_dir_root: str | Path,
    task_workspace: str | Path,
) -> dict[str, Any]:
    """Copy case source files into `task_workspace/inputs` as read-only copies.

    Originals under `case_dir_root/<case_name>` are never modified.
    Returns `status="needs_input"` with `unsupported_scans` if any source is an
    image or scanned PDF with no extractable text.
    """
    src_case = resolve_case_path(Path(case_dir_root), case_name)
    if not src_case.is_dir():
        raise FileNotFoundError(f"Case directory not found: {case_name}")

    inputs_dir = Path(task_workspace).resolve() / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)

    copied: list[str] = []
    unsupported_scans: list[str] = []
    skipped: list[str] = []

    for item in sorted(src_case.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(src_case)
        dest = inputs_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            os.chmod(dest, stat.S_IWRITE | stat.S_IREAD)
        shutil.copy2(item, dest)
        try:
            os.chmod(dest, stat.S_IREAD)
        except OSError:
            pass
        copied.append(str(rel).replace("\\", "/"))
        try:
            _, is_scan = extract_source_pages(dest)
            if is_scan:
                unsupported_scans.append(str(rel).replace("\\", "/"))
        except ValueError:
            skipped.append(str(rel).replace("\\", "/"))

    if unsupported_scans:
        return {
            "status": "needs_input",
            "reason": f"unsupported scan: {', '.join(unsupported_scans)}",
            "inputs_dir": str(inputs_dir),
            "copied": copied,
            "unsupported_scans": unsupported_scans,
            "skipped": skipped,
        }
    return {
        "status": "ready",
        "inputs_dir": str(inputs_dir),
        "copied": copied,
        "unsupported_scans": [],
        "skipped": skipped,
    }
