"""Shared execution budget contract and lane defaults for Arani agents."""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Any


LANE_DEFAULTS: dict[str, tuple[float, int, int]] = {
    "L0": (30.0, 1, 1024),
    "L1": (45.0, 1, 1024),
    "L2": (90.0, 2, 2048),
    "L3": (120.0, 3, 2048),
    "L4": (240.0, 8, 2048),
}


def free_memory_gib():
    """Available Windows physical memory. Unknown readings do not affect routing."""
    import sys
    if sys.platform == "win32":
        import ctypes
        # MEMORYSTATUSEX has two DWORDs followed by seven DWORDLONGs.
        state = (ctypes.c_ulonglong * 8)()
        state[0] = ctypes.sizeof(state)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
            return state[2] / (1 << 30)
    return None


@dataclass
class Budget:
    """Shared time, LLM-call, and token-per-call budget passed down the agent chain."""

    max_seconds: float = 240.0
    max_llm_calls: int = 8
    max_tokens_per_call: int = 2048
    lane: str = "L4"
    agent_mode: str = "local-lite"
    started_at: float = field(default_factory=time.monotonic)
    llm_calls_used: int = 0

    @classmethod
    def for_lane(cls, lane: str = "L4", agent_mode: str = "local-lite") -> "Budget":
        norm_lane = lane if lane in LANE_DEFAULTS else "L4"
        secs, calls, toks = LANE_DEFAULTS[norm_lane]
        return cls(
            max_seconds=secs,
            max_llm_calls=calls,
            max_tokens_per_call=toks,
            lane=norm_lane,
            agent_mode=agent_mode or "local-lite",
        )

    @classmethod
    def from_context(cls, context: dict[str, Any] | None) -> "Budget | None":
        if not isinstance(context, dict):
            return None
        raw = context.get("budget")
        if isinstance(raw, Budget):
            return raw
        if isinstance(raw, dict):
            return cls(
                max_seconds=float(raw.get("max_seconds", 240.0)),
                max_llm_calls=int(raw.get("max_llm_calls", 8)),
                max_tokens_per_call=int(raw.get("max_tokens_per_call", 2048)),
                lane=str(raw.get("lane", "L4")),
                agent_mode=str(raw.get("agent_mode", "local-lite")),
            )
        return None

    def remaining_seconds(self) -> float:
        return max(0.0, self.max_seconds - (time.monotonic() - self.started_at))

    def remaining_calls(self) -> int:
        return max(0, self.max_llm_calls - self.llm_calls_used)

    def exhausted(self) -> bool:
        return self.remaining_seconds() <= 0.0 or self.remaining_calls() <= 0

    def consume_call(self) -> bool:
        """Consume one LLM call slot; return False if budget is already exhausted."""
        if self.exhausted():
            return False
        self.llm_calls_used += 1
        return True

    def allow_deep_agent(self, agent_name: str) -> bool:
        """Deep agents run only in L4 (or L2 for deep_researcher) when budget allows."""
        if self.exhausted() or self.remaining_calls() < 2 or self.remaining_seconds() < 15.0:
            return False
        if agent_name == "deep_researcher" and self.lane in {"L2", "L4"}:
            return True
        return self.lane == "L4"

    def child_budget(self, fraction: float = 0.5) -> "Budget":
        """Create a bounded child budget sharing remaining time and calls."""
        frac = min(1.0, max(0.1, float(fraction)))
        rem_secs = max(1.0, self.remaining_seconds() * frac)
        rem_calls = max(1, int(self.remaining_calls() * frac)) if self.remaining_calls() > 0 else 0
        return Budget(
            max_seconds=rem_secs,
            max_llm_calls=rem_calls,
            max_tokens_per_call=self.max_tokens_per_call,
            lane=self.lane,
            agent_mode=self.agent_mode,
        )
