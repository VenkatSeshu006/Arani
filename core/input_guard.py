"""User-takeover pointer and keyboard input guard (adapted from Jiwa, MIT)."""

from __future__ import annotations

import math
import sys
import time
from typing import Callable

LIMITS: dict[str, float] = {"sensitive": 5.0, "standard": 10.0, "controller": 16.0}


def pointer_mode(value: str | None = None, platform: str | None = None) -> str:
    if isinstance(value, str) and value in LIMITS:
        return value
    plat = platform or sys.platform
    return "standard" if plat == "win32" else "sensitive"


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def moved_during_action(mode: str | None, expected: tuple[float, float], current: tuple[float, float]) -> bool:
    return _dist(expected, current) > LIMITS[pointer_mode(mode)]


class MovementWatcher:
    """Detect user pointer takeover while tolerating tiny jitter or controller drift."""

    def __init__(self, mode: str = "standard") -> None:
        self.mode = pointer_mode(mode)
        self.limit = max(6.0, LIMITS[self.mode])
        self._origin: tuple[float, float] | None = None
        self._anchor: tuple[float, float] | None = None
        self._prev_t = 0.0

    def check(self, point: tuple[float, float], now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        if self._origin is None or self._anchor is None:
            self._origin = self._anchor = point
            self._prev_t = t
            return False
        offset = _dist(self._anchor, point)
        if offset > self.limit:
            return True
        if self.mode == "controller":
            if _dist(self._origin, point) > 64.0:
                return True
            allowance = min(150.0, max(0.0, (t - self._prev_t) * 1000.0)) / 40.0
            self._prev_t = t
            frac = min(1.0, allowance / offset) if offset > 0 else 0.0
            self._anchor = (
                self._anchor[0] + (point[0] - self._anchor[0]) * frac,
                self._anchor[1] + (point[1] - self._anchor[1]) * frac,
            )
        return False


def filter_idle_key_state(
    read_vk: Callable[[int], int],
    idle_ms: Callable[[], int],
    last_event: Callable[[], int] | None = None,
) -> Callable[[int], int]:
    """Ignore latched non-modifier keys when Windows reports >=2s idle time."""
    stale: set[int] = set()
    own_event: list[int | None] = [None]

    def _held(vk: int) -> int:
        # Ignore media play/pause latch and gamepad controller virtual keys.
        if vk == 0xB3 or 0xC3 <= vk <= 0xDA:
            return 0
        state = read_vk(vk)
        if state >= 0:
            stale.discard(vk)
            return state
        if vk <= 18 or vk in {27, 46} or 91 <= vk <= 93 or 160 <= vk <= 165:
            return state
        idle = idle_ms()
        if 2000 <= idle < 0x80000000:
            stale.add(vk)
            return 0
        if own_event[0] is not None and vk in stale and last_event is not None and last_event() == own_event[0]:
            return 0
        stale.discard(vk)
        return state

    return _held
