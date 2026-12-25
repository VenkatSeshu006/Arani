"""
Arani Loop Detector
Reliability Engine v0.5

Detects repeated tool calls that make no progress (using result-change digests)
and tracks per-goal desktop failures so stuck agents stop and re-observe.
"""

import hashlib
import json
import re
from collections import Counter, deque
from typing import Any

GOAL_LIMIT = 2
FAIL_LIMIT = 3
RAN_NOTHING_FREE = 3

LOOP_MESSAGE = (
    "Nothing changed after repeated tries: stop, take a fresh screenshot or "
    "inspect state, and try a different approach or ask the user."
)
STUCK_MESSAGE = (
    "These desktop steps keep failing: stop, re-observe the screen once, "
    "then report what is blocking progress."
)

_SAFE_LOOK_ACTIONS = {"screenshot_capture", "capture_active_window", "take_screenshot"}


def _digest(value: Any) -> str:
    return hashlib.sha1(str(value or "").encode("utf-8", errors="replace")).hexdigest()[:12]


def scrub_error_text(msg: Any) -> str:
    """Strip quoted screen text, URLs, emails, and file paths from error logs."""
    s = str(msg or "")
    s = re.sub(r'[“”]', '"', s)
    s = re.sub(r'"[\s\S]*"|"[^"]*$', '"…"', s)
    s = re.sub(r"'[^'\s][^']*?'(?=[\s.,:;)]|$)", "'…'", s)
    s = re.sub(r"\b[a-z][\w+.-]*://\S+", "[url]", s, flags=re.IGNORECASE)
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", s)
    s = re.sub(r"\b[A-Za-z]:\\\S+", "[path]", s)
    s = re.sub(r"(^|[\s(])~?/[^\s,;)]+", r"\1[path]", s)
    s = re.sub(r"\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b", "[domain]", s, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", s).strip()[:200]


class LoopDetector:
    def __init__(
        self,
        repeat_limit: int = 3,
        goal_limit: int = GOAL_LIMIT,
        fail_limit: int = FAIL_LIMIT,
        ran_nothing_free: int = RAN_NOTHING_FREE,
    ):
        self.repeat_limit = max(2, repeat_limit)
        self.goal_limit = max(1, goal_limit)
        self.fail_limit = max(1, fail_limit)
        self.ran_nothing_free = max(0, ran_nothing_free)
        self.history: list[dict[str, Any]] = []
        self.counts: Counter[str] = Counter()
        self._last_sig: dict[str, str] = {}
        self._unchanged_streak: dict[str, int] = {}
        self._goal_failures: Counter[str] = Counter()
        self._total_failures = 0
        self._free_ran_nothing = 0
        self._action_seq: deque[str] = deque(maxlen=12)
        self._warned_cycles: set[str] = set()

    def detect_ping_pong(self, min_period: int = 2, max_period: int = 3) -> str | None:
        """Detect alternating tool-name cycles like A-B-A-B or A-B-C-A-B-C."""
        seq = list(self._action_seq)
        for period in range(min_period, max_period + 1):
            if len(seq) >= period * 2:
                tail = seq[-period:]
                prev = seq[-2 * period : -period]
                if tail == prev and len(set(tail)) > 1:
                    return "->".join(tail)
        return None

    def check_cycle(self, *, warn_before_block: bool = True) -> dict[str, Any]:
        """Check for ping-pong cycles with optional warn-before-block."""
        cycle = self.detect_ping_pong()
        if not cycle:
            return {"blocked": False, "warned": False, "cycle": None}
        if warn_before_block and cycle not in self._warned_cycles:
            self._warned_cycles.add(cycle)
            return {"blocked": False, "warned": True, "cycle": cycle}
        return {"blocked": True, "warned": False, "cycle": cycle}

    @staticmethod
    def signature(action: str, arguments: dict) -> str:
        return f"{action}:{json.dumps(arguments, sort_keys=True, default=str)}"

    def should_block(self, action: str, arguments: dict) -> bool:
        if action in _SAFE_LOOK_ACTIONS:
            return False
        signature = self.signature(action, arguments)
        # Finite retry allowance for read-only discovery/review actions.
        read_only_actions = {"inspect_file", "list_files", "discover_tests", "analyze_codebase"}
        limit = self.repeat_limit + 2 if action in read_only_actions else self.repeat_limit
        if signature in self._unchanged_streak:
            return self._unchanged_streak[signature] >= limit
        return self.counts[signature] >= limit

    def record(
        self,
        action: str,
        arguments: dict,
        status: str = "attempted",
        result: Any = None,
    ) -> None:
        signature = self.signature(action, arguments)
        self.counts[signature] += 1
        self._action_seq.append(action)

        changed: bool | None = None
        if result is not None:
            sig = _digest(result)
            prev = self._last_sig.get(action)
            changed = prev is None or sig != prev
            self._last_sig[action] = sig
            if changed:
                self._unchanged_streak[signature] = 1
            else:
                self._unchanged_streak[signature] = self._unchanged_streak.get(signature, 0) + 1

        self.history.append({
            "action": action,
            "arguments": arguments.copy(),
            "signature": signature,
            "status": status,
            "attempt": self.counts[signature],
            "changed": changed,
        })

    def record_result(self, action: str, arguments: dict, result: Any) -> bool:
        """Record a post-execution result digest without double-counting the attempt."""
        signature = self.signature(action, arguments)
        sig = _digest(result)
        prev = self._last_sig.get(action)
        changed = prev is None or sig != prev
        self._last_sig[action] = sig
        if changed:
            self._unchanged_streak[signature] = 1
        else:
            self._unchanged_streak[signature] = self._unchanged_streak.get(signature, 0) + 1
        return changed

    def record_goal_outcome(
        self,
        goal: str | None,
        *,
        ok: bool,
        ran_nothing: bool = False,
    ) -> None:
        """Track desktop action goal failures; stale-check errors get a small free allowance."""
        if ok:
            if goal:
                self._goal_failures.pop(goal, None)
            return
        if ran_nothing and self._free_ran_nothing < self.ran_nothing_free:
            self._free_ran_nothing += 1
            return
        self._total_failures += 1
        if goal:
            self._goal_failures[goal] += 1

    def is_goal_stuck(self, goal: str | None = None) -> bool:
        if self._total_failures >= self.fail_limit:
            return True
        if goal and self._goal_failures[goal] >= self.goal_limit:
            return True
        return False

    def reset_goals(self) -> None:
        self._goal_failures.clear()
        self._total_failures = 0
        self._free_ran_nothing = 0
        self._action_seq: deque[str] = deque(maxlen=12)
        self._warned_cycles: set[str] = set()

    def detect_ping_pong(self, min_period: int = 2, max_period: int = 3) -> str | None:
        """Detect alternating tool-name cycles like A-B-A-B or A-B-C-A-B-C."""
        seq = list(self._action_seq)
        for period in range(min_period, max_period + 1):
            if len(seq) >= period * 2:
                tail = seq[-period:]
                prev = seq[-2 * period : -period]
                if tail == prev and len(set(tail)) > 1:
                    return "->".join(tail)
        return None

    def check_cycle(self, *, warn_before_block: bool = True) -> dict[str, Any]:
        """Check for ping-pong cycles with optional warn-before-block."""
        cycle = self.detect_ping_pong()
        if not cycle:
            return {"blocked": False, "warned": False, "cycle": None}
        if warn_before_block and cycle not in self._warned_cycles:
            self._warned_cycles.add(cycle)
            return {"blocked": False, "warned": True, "cycle": cycle}
        return {"blocked": True, "warned": False, "cycle": cycle}

    def get_history(self) -> list[dict]:
        return [entry.copy() for entry in self.history]

    def repeated_actions(self) -> list[dict]:
        return [
            entry.copy()
            for entry in self.history
            if entry["attempt"] >= self.repeat_limit
        ]
