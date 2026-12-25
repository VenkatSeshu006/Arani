"""English window snapping math and command parsing (adapted from Jiwa, MIT)."""

from __future__ import annotations

import re
from typing import Any

_KNOWN_WINDOWS = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "brave": "brave.exe",
    "firefox": "firefox.exe",
    "notepad": "notepad.exe",
    "calculator": "calculatorapp.exe",
    "files": "explorer.exe",
    "explorer": "explorer.exe",
    "vscode": "code.exe",
    "vs code": "code.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "slack": "slack.exe",
    "spotify": "spotify.exe",
}
_ACTIVE_RE = re.compile(r"^(?:active|current|foreground|this window|this app|it|this)$", re.IGNORECASE)


def placement(op: str, box: dict[str, int]) -> dict[str, int]:
    """Compute left/right half-screen coordinates from a work-area dict."""
    half = box["width"] // 2
    if op == "snap_left":
        return {**box, "width": half}
    if op == "snap_right":
        return {**box, "x": box["x"] + half, "width": box["width"] - half}
    return dict(box)


def at_placement(rect: dict[str, int] | None, box: dict[str, int], tol: int = 20) -> bool:
    if not rect:
        return False
    return all(abs(int(rect[k]) - int(box[k])) <= tol for k in ("x", "y", "width", "height"))


def fitted_placement(op: str, work: dict[str, int], measured: dict[str, int] | None) -> dict[str, int]:
    """Keep the window's outer edge on screen if Windows clamps its minimum width."""
    box = placement(op, work)
    if (
        not measured
        or measured["width"] <= box["width"]
        or measured["width"] >= work["width"] - 20
        or abs(measured["height"] - work["height"]) > 20
    ):
        return box
    return {
        **box,
        "width": measured["width"],
        "x": work["x"] if op == "snap_left" else work["x"] + work["width"] - measured["width"],
    }


def _resolve_target(raw: str) -> str | None:
    s = raw.strip().lower().removeprefix("the ").removesuffix(" window").strip()
    if _ACTIVE_RE.match(s):
        return "active"
    if s in _KNOWN_WINDOWS:
        return s.replace("google chrome", "chrome").replace("microsoft edge", "edge").replace("vs code", "vscode")
    return None


def window_command(text: str) -> dict[str, str] | None:
    """Parse English window commands: snap left/right, minimize, maximize, restore, close."""
    s = re.sub(r"[.!?]+$", "", str(text or "").strip().lower())
    m = re.fullmatch(r"(close|minimi[sz]e|maximi[sz]e|restore)\s+(.+)", s)
    if m:
        target = _resolve_target(m.group(2))
        if not target:
            return None
        action = m.group(1).replace("ise", "ize") + "_window"
        return {"action": action, "target": target}

    m = re.fullmatch(
        r"(?:snap|move|put|dock|shift)\s+(.+?)\s+(?:to\s+(?:the\s+)?|on\s+(?:the\s+)?)?(left|right)(?:\s+side|\s+half)?(?:\s+of\s+(?:the\s+)?screen)?",
        s,
    )
    if m:
        target = _resolve_target(m.group(1))
        if target:
            return {"action": f"snap_{m.group(2)}", "target": target}
    return None


def choose_window(windows: list[Any], active: Any = None) -> Any:
    """Prefer the active window, otherwise the most recently used (top of z-order)."""
    if not windows:
        raise ValueError("No matching window is open.")
    return active if active in windows else windows[0]
