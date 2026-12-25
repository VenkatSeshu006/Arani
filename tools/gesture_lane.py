"""Stateful gesture-to-command lane (safe hold -> drag conversion).

Never emits a raw stuck mouse-down event: holds are converted into an atomic
`drag` on release (or `click` if movement is smaller than DRAG_MIN_PX).
Adapted from Open Skydive (MIT).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

MOVE_MIN_PX = 3
DRAG_MIN_PX = 4
SCROLL_PX = 40


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class Gesture:
    kind: str  # move | hold | release | click | double | right | scroll
    x: float
    y: float
    ticks: int = 0


def classify(
    rows: Sequence[Sequence[float]],
    held: bool,
    button_threshold: float = 0.5,
    scroll_threshold: float = 0.5,
    scroll_gain: float = 1.0,
) -> Gesture:
    x, y = float(rows[-1][0]), float(rows[-1][1])
    left = [r[2] > button_threshold for r in rows]
    if any(r[3] > button_threshold for r in rows):
        return Gesture("right", x, y)
    scroll = sum(r[4] for r in rows if abs(r[4]) >= scroll_threshold) * scroll_gain
    if scroll:
        ticks = int(scroll) or (1 if scroll > 0 else -1)
        return Gesture("scroll", x, y, ticks)
    presses = sum(1 for before, now in zip([held, *left[:-1]], left) if now and not before)
    if presses >= 2:
        return Gesture("double", x, y)
    if all(left):
        return Gesture("hold", x, y)
    if held:
        return Gesture("release", x, y)
    if left[0] or presses:
        return Gesture("click", x, y)
    return Gesture("move", x, y)


def to_px(x: float, y: float, capture: Rect) -> tuple[int, int]:
    px = round(capture.x + min(max(x, 0.0), 1.0) * capture.w)
    py = round(capture.y + min(max(y, 0.0), 1.0) * capture.h)
    return min(px, capture.x + capture.w - 1), min(py, capture.y + capture.h - 1)


@dataclass
class Lane:
    capture: Rect
    cursor: tuple[int, int] | None = None
    hold_from: tuple[int, int] | None = None
    sent: list[str] = field(default_factory=list)

    @property
    def held(self) -> bool:
        return self.hold_from is not None

    def lines(self, g: Gesture) -> list[str]:
        x, y = to_px(g.x, g.y, self.capture)
        out: list[str] = []
        if g.kind == "hold":
            if self.hold_from is None:
                self.hold_from = (x, y)
        elif g.kind == "release":
            sx, sy = self.hold_from or (x, y)
            self.hold_from = None
            if abs(sx - x) + abs(sy - y) < DRAG_MIN_PX:
                out.append(f"click {sx} {sy}")
            else:
                out.append(f"drag {sx} {sy} {x} {y}")
        elif self.held:
            self.hold_from = None

        if g.kind == "click":
            out.append(f"click {x} {y}")
        elif g.kind == "double":
            out.append(f"double {x} {y}")
        elif g.kind == "right":
            out.append(f"click {x} {y} right")
        elif g.kind == "scroll":
            out.append(f"scroll {x} {y} 0 {-g.ticks * SCROLL_PX}")
        elif g.kind == "move":
            if self.cursor is None or abs(self.cursor[0] - x) + abs(self.cursor[1] - y) >= MOVE_MIN_PX:
                out.append(f"move {x} {y}")

        self.cursor = (x, y)
        self.sent.extend(out)
        return out
