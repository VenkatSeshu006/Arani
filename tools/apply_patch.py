"""Strict multi-hunk unified diff parser and applier preserving CRLF/LF.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: list[str] = field(default_factory=list)


def parse_patch(patch_text: str) -> tuple[str | None, list[Hunk], bool]:
    target_path: str | None = None
    hunks: list[Hunk] = []
    current: Hunk | None = None
    is_creation = False

    for raw in patch_text.splitlines():
        if raw.startswith("--- "):
            src = raw[4:].strip().split("\t")[0].strip()
            if src.startswith(("a/", "b/")):
                src = src[2:]
            if src in {"/dev/null", "dev/null"}:
                is_creation = True
            continue
        if raw.startswith("+++ "):
            dst = raw[4:].strip().split("\t")[0].strip()
            if dst.startswith(("b/", "a/")):
                dst = dst[2:]
            if dst not in {"/dev/null", "dev/null"}:
                target_path = dst
            continue
        m = _HUNK_HEADER_RE.match(raw)
        if m:
            current = Hunk(
                old_start=int(m.group(1)),
                old_count=int(m.group(2)) if m.group(2) is not None else 1,
                new_start=int(m.group(3)),
                new_count=int(m.group(4)) if m.group(4) is not None else 1,
            )
            hunks.append(current)
            continue
        if current is not None:
            if raw.startswith((" ", "+", "-")):
                current.lines.append(raw)
            elif raw == "":
                current.lines.append(" ")
            elif raw == r"\ No newline at end of file":
                continue

    if not hunks:
        raise ValueError("No hunks found in patch.")
    return target_path, hunks, is_creation


def apply_hunks(original: str, hunks: list[Hunk], *, eol: str | None = None) -> str:
    """Apply parsed hunks cleanly; raises ValueError on any context mismatch."""
    line_ending = eol if eol is not None else ("\r\n" if "\r\n" in original else "\n")
    had_trailing_newline = original.endswith(("\n", "\r\n")) if original else False
    src_lines = [ln.rstrip("\r\n") for ln in original.splitlines()]
    out: list[str] = []
    cursor = 0

    for hunk in hunks:
        start_idx = max(0, hunk.old_start - 1) if hunk.old_count > 0 else hunk.old_start
        if start_idx < cursor:
            raise ValueError(f"Overlapping hunk at line {hunk.old_start}.")
        out.extend(src_lines[cursor:start_idx])
        idx = start_idx
        for raw in hunk.lines:
            tag = raw[0]
            body = raw[1:]
            if tag == " ":
                if idx >= len(src_lines) or src_lines[idx] != body:
                    raise ValueError(f"Context mismatch at line {idx + 1}: expected {body!r}.")
                out.append(src_lines[idx])
                idx += 1
            elif tag == "-":
                if idx >= len(src_lines) or src_lines[idx] != body:
                    raise ValueError(f"Removal mismatch at line {idx + 1}: expected {body!r}.")
                idx += 1
            elif tag == "+":
                out.append(body)
        cursor = idx

    out.extend(src_lines[cursor:])
    joined = line_ending.join(out)
    if (had_trailing_newline or (not original and out)) and out:
        joined += line_ending
    return joined


def apply_unified_patch(original: str, patch_text: str) -> str:
    _, hunks, _ = parse_patch(patch_text)
    return apply_hunks(original, hunks)
