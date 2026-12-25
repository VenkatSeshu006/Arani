"""Compact accessibility element table formatter for vision prompts.

Adapted from Open Skydive (MIT).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

MAX_ELEMENTS = 150
PROMPT_VALUE_CHARS = 60


def _clean_text(val: Any, limit: int = PROMPT_VALUE_CHARS) -> str:
    if not isinstance(val, str):
        return ""
    s = " ".join("".join(ch if ch.isprintable() else " " for ch in val).split())
    return s[:limit]


def element_name(el: dict[str, Any]) -> str:
    for key in ("title", "label", "placeholder", "id"):
        text = _clean_text(el.get(key))
        if text:
            return text
    return ""


def element_role(el: dict[str, Any]) -> str:
    r = str(el.get("role") or "")
    return (r[2:] if r.startswith("AX") else r).lower() or "element"


def _quote(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


@dataclass
class ElementTable:
    table_id: str
    frame_seq: int
    width: int
    height: int
    elements: dict[int, dict[str, Any]]
    t: float = field(default_factory=time.monotonic)

    def get(self, element_id: int) -> dict[str, Any] | None:
        return self.elements.get(element_id)

    def __len__(self) -> int:
        return len(self.elements)

    def in_frame(self, el: dict[str, Any]) -> bool:
        cx = int(el.get("x", 0)) + int(el.get("w", 0)) // 2
        cy = int(el.get("y", 0)) + int(el.get("h", 0)) // 2
        return 0 <= cx < self.width and 0 <= cy < self.height

    def lines(self, space: str = "pixels", limit: int = MAX_ELEMENTS) -> list[str]:
        out: list[str] = []
        for idx, el in self.elements.items():
            if len(out) >= limit:
                break
            if not self.in_frame(el):
                continue
            cx = int(el.get("x", 0)) + int(el.get("w", 0)) // 2
            cy = int(el.get("y", 0)) + int(el.get("h", 0)) // 2
            if space == "norm1000":
                cx = round(cx * 1000 / max(1, self.width))
                cy = round(cy * 1000 / max(1, self.height))
            name = element_name(el)
            line = f"#{idx} {element_role(el)}"
            if name:
                line += " " + _quote(name)
            val = _clean_text(el.get("value"))
            if val and val != name:
                line += " = " + _quote(val)
            line += f" @{cx},{cy}"
            out.append(line)
        return out
