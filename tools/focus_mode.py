"""Focus mode distraction monitor for Arani (timed blocks, gentle nudges)."""

from __future__ import annotations

import re
import time
from typing import Any, Iterable
from urllib.parse import urlparse

CHECK_SECONDS = 20
DRIFT_CHECKS = 2
NUDGE_GAP_SECONDS = 180
MIN_MINUTES = 5
MAX_MINUTES = 240

DEFAULT_DISTRACTIONS: tuple[str, ...] = (
    "youtube.com", "YouTube", "reddit.com", "x.com", "twitter.com",
    "tiktok.com", "instagram.com", "facebook.com", "netflix.com", "Netflix",
    "twitch.tv", "Twitch", "Steam", "Epic Games", "Roblox", "Minecraft",
    "League of Legends", "Fortnite", "Valorant", "Counter-Strike",
    "disneyplus.com", "primevideo.com",
)


def parse_distractions(text: str | None) -> list[str]:
    items = [
        re.sub(r"/.*$", "", re.sub(r"^(?:https?://)?(?:www\.)?", "", part.strip(), flags=re.IGNORECASE))
        for part in re.split(r"[,;\n]", str(text or ""))
    ]
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if 2 <= len(item) <= 60 and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out[:60]


def _host_of(url: str) -> str:
    raw = url if re.match(r"^[a-z]+:", url, re.IGNORECASE) else f"https://{url}"
    try:
        return re.sub(r"^www\.", "", (urlparse(raw).hostname or "").lower())
    except Exception:
        return ""


def find_distraction(
    front: dict[str, Any] | None,
    distractions: Iterable[str] = DEFAULT_DISTRACTIONS,
) -> str | None:
    """Return matching distraction entry for the front window, or None."""
    if not front:
        return None
    app = str(front.get("app") or "").strip()
    if app.lower() == "arani":
        return None
    title = str(front.get("title") or "")
    url = str(front.get("url") or "")
    host = _host_of(url) if url else ""
    app_low = app.lower()

    for entry in distractions:
        e = entry.lower()
        is_domain = bool(re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$", e))
        if is_domain:
            if host and (host == e or host.endswith("." + e)):
                return entry
            if not host and re.search(rf"(^|[^a-z0-9]){re.escape(e)}($|[^a-z0-9])", title, re.IGNORECASE):
                return entry
        else:
            if e in app_low:
                return entry
            if not host and re.search(rf"(^|\W){re.escape(e)}($|\W)", title, re.IGNORECASE):
                return entry
    return None


def start_block(minutes: float = 25, task: str = "", now: float | None = None) -> dict[str, Any]:
    t0 = time.time() if now is None else now
    clamped = round(max(MIN_MINUTES, min(MAX_MINUTES, float(minutes or 25))))
    return {
        "started_at": t0,
        "until": t0 + clamped * 60,
        "minutes": clamped,
        "task": str(task or "").strip()[:120],
        "streak": 0,
        "drifts": 0,
        "nudged_at": 0.0,
        "on": None,
    }


def check_focus(
    block: dict[str, Any],
    front: dict[str, Any] | None,
    distractions: Iterable[str] = DEFAULT_DISTRACTIONS,
    now: float | None = None,
) -> dict[str, Any]:
    t = time.time() if now is None else now
    if t >= float(block["until"]):
        return {"end": True}
    hit = find_distraction(front, distractions)
    if not hit:
        block["streak"] = 0
        block["on"] = None
        return {}
    if block.get("on") != hit:
        block["drifts"] = int(block.get("drifts", 0)) + 1
    block["on"] = hit
    block["streak"] = int(block.get("streak", 0)) + 1
    if block["streak"] >= DRIFT_CHECKS and t - float(block.get("nudged_at", 0)) >= NUDGE_GAP_SECONDS:
        block["nudged_at"] = t
        return {"nudge": hit}
    return {}
