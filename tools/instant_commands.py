"""Zero-LLM instant desktop command grammar (adapted from Open Skydive, MIT)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 120
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
MAX_OPEN_CHARS = 60

_TASKY_RE = re.compile(
    r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]",
    re.IGNORECASE,
)
_ARTICLE_RE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.IGNORECASE)
_OPEN_NAME_RE = re.compile(r"^[\w .'&+~/-]+$")
_POLITE_RE = re.compile(r"^(?:please\s+|hey\s+arani[,\s]+|arani[,\s]+|can you\s+|could you\s+)+", re.IGNORECASE)
_SCROLL_RE = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more))?$",
    re.IGNORECASE,
)
_PAGE_SCROLL_RE = re.compile(
    r"^(?:scroll|go|move)\s+(up|down)\s+(?:by\s+)?"
    r"(?:(half)\s+(?:a\s+|of\s+a\s+)?|(a|one|two|three|four|five|\d{1,2})\s+(?:full\s+|whole\s+|entire\s+)?)"
    r"(?:page|screen)s?$",
    re.IGNORECASE,
)
_PAGE_KEY_RE = re.compile(r"^page\s+(up|down)$", re.IGNORECASE)
_ANOTHER_PAGE_RE = re.compile(r"^(?:another|one\s+more|next)\s+(?:full\s+)?(?:page|screen)$", re.IGNORECASE)
_TAB_RE = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.IGNORECASE)
_ZOOM_RE = re.compile(r"^zoom\s+(in|out)$", re.IGNORECASE)
_CLICK_RE = re.compile(r"^(double[\s-]?click|right[\s-]?click|click)(?:\s+(?:here|there|it|that))?$", re.IGNORECASE)
_REPEAT_RE = re.compile(
    r"^(?:(again|once\s+more|one\s+more\s+time|keep\s+going|keep\s+scrolling|scroll\s+more|more)"
    r"|((?:a\s+)?(?:little|tiny|bit|wee)(?:\s+bit)?\s+more))$",
    re.IGNORECASE,
)
_NUM = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


@dataclass(frozen=True)
class Intent:
    kind: str  # open | scroll | press | click | repeat
    text: str = ""
    keys: tuple[str, ...] = ()
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    scale: float = 1.0
    pages: float = 0.0


def _clean(text: str) -> str:
    s = text.strip().replace("’", "'")
    s = _POLITE_RE.sub("", s)
    s = re.sub(r",?\s+please[.!]*$", "", s, flags=re.IGNORECASE)
    return s.rstrip(" .!").strip()


def match_instant(
    text: str,
    *,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    platform: str = "windows",
) -> Intent | None:
    """Match unambiguous single-action desktop commands without calling an LLM."""
    if not isinstance(text, str) or "\n" in text.strip():
        return None
    s = _clean(text)
    if not s:
        return None

    m = _REPEAT_RE.match(s)
    if m and last_scroll is not None:
        t_now = time.monotonic() if now is None else now
        if 0 <= t_now - last_scroll[0] <= REPEAT_WINDOW_S:
            return Intent("repeat", dx=last_scroll[1], dy=last_scroll[2], scale=0.5 if m.group(2) else 1.0)

    if _ANOTHER_PAGE_RE.match(s):
        if last_scroll is not None:
            t_now = time.monotonic() if now is None else now
            if 0 <= t_now - last_scroll[0] <= REPEAT_WINDOW_S:
                return Intent("repeat", dx=last_scroll[1], dy=last_scroll[2], scale=1.0)
        return Intent("scroll", pages=1.0)

    m = _TAB_RE.match(s)
    if m:
        return Intent("press", keys=("control", "tab") if m.group(1).lower() == "next" else ("control", "shift", "tab"))

    m = _ZOOM_RE.match(s)
    if m:
        mod = "cmd" if platform == "macos" else "control"
        return Intent("press", keys=(mod, "=" if m.group(1).lower() == "in" else "-"))

    m = _PAGE_KEY_RE.match(s)
    if m:
        return Intent("scroll", pages=1.0 if m.group(1).lower() == "down" else -1.0)

    m = _PAGE_SCROLL_RE.match(s)
    if m:
        sign = 1.0 if m.group(1).lower() == "down" else -1.0
        if m.group(2):
            return Intent("scroll", pages=sign * 0.5)
        raw_n = m.group(3).lower()
        n = _NUM.get(raw_n, int(raw_n) if raw_n.isdigit() else 1)
        return Intent("scroll", pages=sign * max(1, min(n, 10)))

    m = _SCROLL_RE.match(s)
    if m:
        sign = 1 if m.group(1).lower() == "down" else -1
        amt = m.group(2)
        word = (m.group(3) or "").lower()
        if amt:
            notches = max(1, min(int(amt), MAX_NOTCHES))
        elif "little" in word or "bit" in word:
            notches = 1
        elif "lot" in word:
            notches = 6
        else:
            notches = DEFAULT_NOTCHES
        return Intent("scroll", dy=sign * notches * NOTCH_PX)

    m = _CLICK_RE.match(s)
    if m:
        kind = m.group(1).lower().replace("-", " ").replace("  ", " ")
        if kind.startswith("double"):
            return Intent("click", count=2)
        if kind.startswith("right"):
            return Intent("click", button="right")
        return Intent("click")

    m = re.match(r"^open\s+(.+)$", s, re.IGNORECASE)
    if m:
        target = m.group(1).strip().strip('"\'')
        if (
            target
            and len(target) <= MAX_OPEN_CHARS
            and not _TASKY_RE.search(target)
            and _OPEN_NAME_RE.match(target)
            and not _ARTICLE_RE.match(target)
        ):
            return Intent("open", text=target)

    return None
