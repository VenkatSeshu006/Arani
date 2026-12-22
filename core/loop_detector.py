"""
Arani Loop Detector
Reliability Engine v0.4

Detects repeated tool calls that provide no new progress.
"""

import json
from collections import Counter
from typing import Any


class LoopDetector:
    def __init__(self, repeat_limit: int = 3):
        self.repeat_limit = max(2, repeat_limit)
        self.history: list[dict[str, Any]] = []
        self.counts: Counter[str] = Counter()

    @staticmethod
    def signature(action: str, arguments: dict) -> str:
        return f"{action}:{json.dumps(arguments, sort_keys=True, default=str)}"

    def should_block(self, action: str, arguments: dict) -> bool:
        signature = self.signature(action, arguments)
        # Finite retry allowance for read-only discovery/review actions.
        read_only_actions = {"inspect_file", "list_files", "discover_tests", "analyze_codebase"}
        limit = self.repeat_limit + 2 if action in read_only_actions else self.repeat_limit
        return self.counts[signature] >= limit

    def record(
        self,
        action: str,
        arguments: dict,
        status: str = "attempted",
    ) -> None:
        signature = self.signature(action, arguments)
        self.counts[signature] += 1

        self.history.append({
            "action": action,
            "arguments": arguments.copy(),
            "signature": signature,
            "status": status,
            "attempt": self.counts[signature],
        })

    def get_history(self) -> list[dict]:
        return [entry.copy() for entry in self.history]

    def repeated_actions(self) -> list[dict]:
        return [
            entry.copy()
            for entry in self.history
            if entry["attempt"] >= self.repeat_limit
        ]
