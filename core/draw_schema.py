"""Strict validator for structured Skydive overlay draw payloads.

Zero model-written code or eval: only structured beats and safe mark kinds.
"""

from __future__ import annotations

from typing import Any

MAX_BEATS = 12
MAX_MARKS = 40
MAX_POINTS = 200
MAX_COLUMNS = 6
MAX_ROWS = 12
MAX_BARS = 12

TONES = frozenset({"accent", "teal", "amber", "coral", "lilac", "sky", "lime", "red", "white"})
SCREEN_KINDS = frozenset({"ring", "frame", "point", "underline", "arrow", "line", "spotlight", "label"})
CARD_KINDS = frozenset({"card", "note", "list", "table", "bars", "button"})
ALLOWED_KINDS = SCREEN_KINDS | CARD_KINDS
ALLOWED_EDITS = frozenset({"recolor", "move", "erase", "clear"})


def _has_target(target: Any) -> bool:
    if not isinstance(target, dict):
        return False
    if target.get("text") or target.get("id") is not None:
        return True
    return isinstance(target.get("x"), (int, float)) and isinstance(target.get("y"), (int, float))


def validate_draw_payload(payload: dict[str, Any]) -> tuple[bool, list[str], dict[str, Any]]:
    """Validate a draw payload; returns `(ok, errors, normalized_payload)`."""
    if not isinstance(payload, dict):
        return False, ["Draw payload must be a JSON object."], {}
    errors: list[str] = []
    beats = payload.get("beats") or []
    edits = payload.get("edit") or []
    if not isinstance(beats, list) or not isinstance(edits, list):
        return False, ["`beats` and `edit` must be lists."], {}
    if not beats and not edits:
        errors.append("Provide at least one beat or edit.")
    if len(beats) > MAX_BEATS:
        errors.append(f"At most {MAX_BEATS} beats are allowed.")

    norm_beats: list[dict[str, Any]] = []
    for i, beat in enumerate(beats[:MAX_BEATS]):
        if not isinstance(beat, dict):
            errors.append(f"beat {i + 1}: must be an object.")
            continue
        say = str(beat.get("say") or "")[:240]
        marks = beat.get("marks") or []
        if not isinstance(marks, list):
            errors.append(f"beat {i + 1}: marks must be a list.")
            continue
        if len(marks) > MAX_MARKS:
            errors.append(f"beat {i + 1}: at most {MAX_MARKS} marks allowed.")
        if not say.strip() and not marks:
            errors.append(f"beat {i + 1}: needs say or marks.")
        norm_marks: list[dict[str, Any]] = []
        for j, m in enumerate(marks[:MAX_MARKS]):
            if not isinstance(m, dict):
                errors.append(f"beat {i + 1} mark {j + 1}: must be an object.")
                continue
            kind = str(m.get("kind") or "")
            if kind not in ALLOWED_KINDS:
                errors.append(f"beat {i + 1} mark {j + 1}: unsupported kind '{kind}'.")
                continue
            tone = m.get("tone")
            if tone is not None and tone not in TONES:
                errors.append(f"beat {i + 1} mark {j + 1}: invalid tone '{tone}'.")
                continue
            where = f"beat {i + 1} mark {j + 1} ({kind})"
            if kind in {"line", "arrow"}:
                pts = m.get("points")
                has_pts = isinstance(pts, list) and 2 <= len(pts) <= MAX_POINTS
                if not has_pts and not _has_target(m.get("at")):
                    errors.append(f"{where}: needs points (2..{MAX_POINTS}) or at.")
                    continue
            elif kind in SCREEN_KINDS and not _has_target(m.get("at")):
                errors.append(f"{where}: needs at (text, id, or x/y).")
                continue
            if kind == "label" and not (m.get("text") or m.get("label")):
                errors.append(f"{where}: needs text or label.")
                continue
            if kind == "card" and not (m.get("text") or m.get("heading")):
                errors.append(f"{where}: needs text or heading.")
                continue
            if kind == "note" and not m.get("text"):
                errors.append(f"{where}: needs text.")
                continue
            if kind == "list" and not (isinstance(m.get("items"), list) and m["items"]):
                errors.append(f"{where}: needs non-empty items.")
                continue
            if kind == "table":
                cols = m.get("columns") or []
                rows = m.get("rows") or []
                if not (2 <= len(cols) <= MAX_COLUMNS) or not (1 <= len(rows) <= MAX_ROWS):
                    errors.append(f"{where}: needs 2..{MAX_COLUMNS} columns and 1..{MAX_ROWS} rows.")
                    continue
            if kind == "bars":
                bars = m.get("bars") or []
                if not (2 <= len(bars) <= MAX_BARS):
                    errors.append(f"{where}: needs 2..{MAX_BARS} bars.")
                    continue
            if kind == "button":
                action = m.get("action")
                if not m.get("text") or not isinstance(action, dict) or action.get("do") not in {"ask", "open", "copy"}:
                    errors.append(f"{where}: needs text and action {{do: ask|open|copy, value}}.")
                    continue
            norm_marks.append(dict(m))
        norm_beats.append({"say": say, "marks": norm_marks, "wait": beat.get("wait")})

    norm_edits: list[dict[str, Any]] = []
    for k, ed in enumerate(edits[:20]):
        if not isinstance(ed, dict) or ed.get("do") not in ALLOWED_EDITS:
            errors.append(f"edit {k + 1}: invalid edit operation.")
            continue
        if ed["do"] != "clear" and not ed.get("part"):
            errors.append(f"edit {k + 1}: needs part id.")
            continue
        norm_edits.append(dict(ed))

    return (len(errors) == 0), errors, {"beats": norm_beats, "edit": norm_edits, "keep": bool(payload.get("keep"))}
