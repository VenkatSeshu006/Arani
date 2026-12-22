"""Lightweight post-write syntax & optional LSP diagnostics for Arani."""

import ast
import json
import shutil
import subprocess
from pathlib import Path


def check_file_diagnostics(file_path: str | Path, use_external_lsp: bool = False) -> list[dict]:
    """Return a list of diagnostic dicts {line, severity, message, source} for a file."""
    path = Path(file_path)
    if not path.is_file():
        return []

    suffix = path.suffix.lower()
    diagnostics: list[dict] = []

    if suffix == ".py":
        try:
            source = path.read_text(encoding="utf-8")
            ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            diagnostics.append({
                "line": exc.lineno or 1,
                "severity": "error",
                "message": exc.msg,
                "source": "python-ast",
            })
        if use_external_lsp and shutil.which("pyright"):
            try:
                proc = subprocess.run(
                    ["pyright", "--outputjson", str(path)],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                data = json.loads(proc.stdout or "{}")
                for d in data.get("generalDiagnostics", [])[:10]:
                    diagnostics.append({
                        "line": d.get("range", {}).get("start", {}).get("line", 0) + 1,
                        "severity": d.get("severity", "warning"),
                        "message": d.get("message", ""),
                        "source": "pyright",
                    })
            except Exception:
                pass

    elif suffix == ".json":
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            diagnostics.append({
                "line": exc.lineno,
                "severity": "error",
                "message": exc.msg,
                "source": "json",
            })

    return diagnostics
