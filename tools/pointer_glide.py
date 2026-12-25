"""Quintic smoothstep pointer path generator and viewport-calibrated wheel delta.

Adapted from Jiwa app/pointer-tracking.js (MIT).
"""

from __future__ import annotations

import math


def glide_points(
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    slow: bool = False,
) -> list[tuple[int, int]]:
    """Generate monotonically eased waypoints strictly inside start->end (no overshoot)."""
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dist = math.hypot(dx, dy)
    if dist == 0:
        return []
    ms = round(min(330 if slow else 198, (68 if slow else 35) + math.sqrt(dist) * (7 if slow else 4.7)))
    frames = max(1, min(math.ceil(dist), round(ms / 12)))
    pts: list[tuple[int, int]] = []
    prev = (round(start[0]), round(start[1]))
    for i in range(1, frames + 1):
        t = i / frames
        u = t * t * t * (10 + t * (-15 + 6 * t))
        p = (round(start[0] + dx * u), round(start[1] + dy * u))
        if p != prev:
            pts.append(p)
            prev = p
    return pts


def page_wheel(pages: float, height: float) -> int:
    """Convert page count to 120-unit Windows wheel notches (85% viewport per page)."""
    if not math.isfinite(pages) or pages == 0 or abs(pages) > 10 or not math.isfinite(height) or height < 1:
        raise ValueError("pages must be non-zero in [-10, 10] and height must be >= 1.")
    notches = min(25, max(1, round((height * 0.85 * abs(pages)) / 120.0)))
    return (1 if pages > 0 else -1) * 120 * notches
