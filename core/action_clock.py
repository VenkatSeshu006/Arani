"""Monotonic 6-clock per-action latency profiler (adapted from Open Skydive, MIT)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


class SessionClock:
    def __init__(self) -> None:
        self.t0_mono = time.monotonic()
        self.t0_wall = time.time()

    def now(self) -> float:
        return time.monotonic() - self.t0_mono

    def from_mono(self, mono: float) -> float:
        return mono - self.t0_mono

    def wall(self, t: float) -> float:
        return self.t0_wall + t


def _ms(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return round((b - a) * 1000.0, 1)


@dataclass
class ActionTiming:
    turn: int
    index: int
    command: str
    frame_t: float | None = None
    request_t: float | None = None
    headers_t: float | None = None
    line_start_t: float | None = None
    line_done_t: float | None = None
    dispatched_t: float | None = None
    app_response_t: float | None = None
    feedback_t: float | None = None
    extra: dict = field(default_factory=dict)

    def clocks(self) -> dict[str, float | None]:
        headers = self.headers_t if self.headers_t is not None else self.request_t
        return {
            "observation": _ms(self.frame_t, self.request_t),
            "transport": _ms(self.request_t, self.headers_t),
            "inference": _ms(headers, self.line_start_t),
            "dispatch": _ms(self.line_done_t, self.dispatched_t),
            "app_response": _ms(self.dispatched_t, self.app_response_t),
            "feedback": _ms(self.app_response_t, self.feedback_t),
            "line": _ms(self.line_start_t, self.line_done_t),
            "total": _ms(self.frame_t, self.dispatched_t),
        }
