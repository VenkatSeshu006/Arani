"""Pen stroke shape classifier and natural-language placement helper."""

from __future__ import annotations

import math
from typing import Sequence

Point = Sequence[float]


def _dist(a: Point, b: Point) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def shape_of(points: Sequence[Point]) -> str | None:
    """Classify a stroke as dot, circle, scribble, underline, line, or curve."""
    if not points:
        return None
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    w = max(xs) - min(xs)
    h = max(ys) - min(ys)
    diag = math.hypot(w, h)
    if diag < 12:
        return "dot"
    length = 0.0
    turns = 0
    prev_dir: int | None = None
    for i in range(1, len(points)):
        length += _dist(points[i - 1], points[i])
        dx = float(points[i][0]) - float(points[i - 1][0])
        if abs(dx) < 2:
            continue
        direction = 1 if dx > 0 else -1
        if prev_dir is not None and direction != prev_dir:
            turns += 1
        prev_dir = direction
    gap = _dist(points[0], points[-1])
    if turns >= 4 and length > 3 * diag:
        return "scribble"
    if gap < 0.35 * diag and length > 1.6 * diag:
        return "circle"
    if length < 1.2 * gap:
        return "underline" if h < 0.3 * w else "line"
    return "curve"


def place_of(point: Point, rect: Sequence[float]) -> str:
    """Describe where `point` sits inside `rect` [x, y, w, h] as a short phrase."""
    rx, ry, rw, rh = (float(v) for v in rect)
    rw = max(rw, 1.0)
    rh = max(rh, 1.0)
    col_idx = min(2, max(0, int(((float(point[0]) - rx) / rw) * 3)))
    row_idx = min(2, max(0, int(((float(point[1]) - ry) / rh) * 3)))
    col = ("left", "", "right")[col_idx]
    row = ("top", "", "bottom")[row_idx]
    label = " ".join(part for part in (row, col) if part)
    return f"the {label or 'middle'}"


def _centre(points: Sequence[Point]) -> tuple[float, float]:
    n = max(len(points), 1)
    return (
        sum(float(p[0]) for p in points) / n,
        sum(float(p[1]) for p in points) / n,
    )


def describe_marks(strokes: Sequence[Sequence[Point]], rect: Sequence[float]) -> str:
    """Return one concise sentence describing up to 8 pen strokes on a screenshot."""
    parts: list[str] = []
    for pts in list(strokes)[:8]:
        if not pts:
            continue
        shape = shape_of(pts)
        where = place_of(_centre(pts), rect)
        if shape == "dot":
            parts.append(f"tapped {where}")
        elif shape == "circle":
            parts.append(f"circled something at {where}")
        elif shape == "scribble":
            parts.append(f"scribbled over something at {where}")
        elif shape == "underline":
            parts.append(f"underlined something at {where}")
        elif shape == "line":
            parts.append(f"drew a line from {place_of(pts[0], rect)} to {place_of(pts[-1], rect)}")
        else:
            parts.append(f"drew around {where}")
    if not parts:
        return ""
    joined = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])}, then {parts[-1]}"
    return f"My pen marks are drawn on it in teal: I {joined}. That's what I mean."
