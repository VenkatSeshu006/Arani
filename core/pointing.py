"""Screen coordinate mapping, staleness checks, and typing verification.

Supports both raw screenshot pixel coordinates and normalized 0-1000 grids
(`norm1000`, used by Qwen3-VL / Qwen3.5), plus UIA control rematching and
post-typing verification.
"""

from __future__ import annotations

import math
from typing import Any, Sequence


def shot_map(
    area: Sequence[float],
    img_w: float,
    img_h: float,
    scale: str = "pixels",
) -> dict[str, Any]:
    x, y, w, h = area
    gw, gh = (1000.0, 1000.0) if scale == "norm1000" else (float(img_w), float(img_h))
    return {
        "origin": (float(x), float(y)),
        "sx": float(w) / max(gw, 1.0),
        "sy": float(h) / max(gh, 1.0),
        "size": (gw, gh),
        "scale": scale,
    }


def to_screen(mapping: dict[str, Any], x: float, y: float) -> tuple[int, int]:
    ox, oy = mapping["origin"]
    return (round(ox + x * mapping["sx"]), round(oy + y * mapping["sy"]))


def shot_fits(area: Sequence[float], img_w: float, img_h: float, tolerance: float = 0.02) -> bool:
    """Verify screenshot aspect ratio matches the mapped screen area within tolerance."""
    _, _, w, h = area
    if w <= 0 or h <= 0 or img_w <= 0 or img_h <= 0:
        return False
    return abs((w / h) / (img_w / img_h) - 1.0) <= tolerance


def shot_problem(shot: dict[str, Any] | None, turn: int) -> str | None:
    """Return a user-facing reason if a screenshot is too stale or unaligned to click."""
    if not shot:
        return "Take a screenshot first, then give x, y coordinates."
    if shot.get("unmapped"):
        return "That screenshot does not align with the window on screen."
    if shot.get("turn") != turn:
        return "That screenshot is from an earlier turn; take a fresh screenshot first."
    if shot.get("used"):
        return "Something was clicked since that screenshot; take a fresh screenshot."
    return None


def shape_radius(w: float, h: float, role: str = "", r: float | None = None) -> float:
    if r is not None and math.isfinite(r):
        return max(0.0, float(r))
    short = min(w, h)
    long_side = max(w, h)
    ro = str(role or "").lower()
    if any(tok in ro for tok in ("check", "radio", "switch", "toggle")) and long_side <= 40:
        return short / 2.0
    if any(tok in ro for tok in ("field", "text area", "combo", "search", "table", "list", "window", "cell", "row")):
        return max(4.0, min(12.0, short * 0.12))
    if short <= 56:
        return short / 2.0
    if long_side <= 120 and long_side < short * 1.4:
        return short / 2.0
    return max(8.0, min(18.0, short * 0.12))


def snap_rect(
    rect: Sequence[float],
    controls: Sequence[Sequence[float]],
    min_iou: float = 0.35,
) -> list[float] | None:
    """Snap a guessed rectangle to the best-overlapping control of similar size."""
    x, y, w, h = rect
    area = w * h
    if area <= 0:
        return None
    best: list[float] | None = None
    best_fit = min_iou
    for b in controls:
        if len(b) != 4 or b[2] <= 0 or b[3] <= 0:
            continue
        ratio = (b[2] * b[3]) / area
        if ratio < 0.4 or ratio > 2.5:
            continue
        ix = max(0.0, min(x + w, b[0] + b[2]) - max(x, b[0]))
        iy = max(0.0, min(y + h, b[1] + b[3]) - max(y, b[1]))
        inter = ix * iy
        fit = inter / (area + b[2] * b[3] - inter)
        if fit > best_fit:
            best_fit = fit
            best = [float(v) for v in b]
    return best


def fit_window(
    rect: Sequence[float],
    windows: Sequence[Sequence[float]],
) -> list[float] | None:
    """Snap a window-sized box to the closest open window frame within 6% (16-48 px)."""
    x, y, w, h = rect
    best: list[float] | None = None
    best_off = float("inf")
    for b in windows:
        if len(b) != 4 or b[2] <= 0 or b[3] <= 0:
            continue
        tx = max(16.0, min(48.0, b[2] * 0.06))
        ty = max(16.0, min(48.0, b[3] * 0.06))
        dl = abs(x - b[0])
        dr = abs((x + w) - (b[0] + b[2]))
        dt = abs(y - b[1])
        db = abs((y + h) - (b[1] + b[3]))
        if dl > tx or dr > tx or dt > ty or db > ty:
            continue
        off = dl + dr + dt + db
        if off < best_off:
            best_off = off
            best = [float(v) for v in b]
    return best


def rematch(
    expected: dict[str, Any] | None,
    fresh: Sequence[dict[str, Any]],
    control_id: int,
) -> dict[str, Any] | None:
    """Recover a live control when list indices shift after a UI update."""
    if not expected:
        return None

    def _same(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return a.get("role") == b.get("role") and str(a.get("label") or "").strip() == str(b.get("label") or "").strip()

    idx = control_id - 1
    if 0 <= idx < len(fresh) and _same(expected, fresh[idx]):
        return fresh[idx]
    if not str(expected.get("label") or "").strip():
        return None
    ex, ey = (expected.get("bounds") or (0, 0, 0, 0))[:2]
    hits = [c for c in fresh if _same(expected, c)]
    if not hits:
        return None
    hits.sort(key=lambda c: math.hypot((c.get("bounds") or (0, 0))[0] - ex, (c.get("bounds") or (0, 0))[1] - ey))
    return hits[0]


def may_type(editable: bool, focus_type: str | None, clicked_spot: bool) -> bool:
    """Only type into editable fields, or right after clicking inside a custom window/pane."""
    if editable:
        return True
    return clicked_spot and (focus_type is None or focus_type.lower() in {"window", "pane"})


def type_verdict(before: str | None, now: str | None, text: str) -> str:
    """Verify whether typed text landed in a field: 'took', 'dropped', or 'unconfirmed'."""
    if not now:
        return "unconfirmed"
    prev = before or ""
    want = " ".join(str(text or "").lower().split())[:40]
    norm_now = " ".join(now.lower().split())
    if now == prev and want and want not in norm_now:
        return "dropped"
    return "took"
