"""Model cooldown and fallback tracker for Arani.

Classifies quota/rate/auth/missing/network errors, extracts reset timestamps,
and selects the first available fallback model or provider.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Iterable

MIN_S = 60.0
HOUR_S = 3600.0

COOLDOWN_SECONDS: dict[str, float] = {
    "limit": 5 * MIN_S,
    "credit": 60 * MIN_S,
    "busy": 2 * MIN_S,
    "auth": 10 * MIN_S,
    "missing": 30 * MIN_S,
    "down": 2 * MIN_S,
}

_CREDIT_RE = re.compile(r"insufficient[_ ]quota|credit balance|billing|payment required|\b402\b|out of credits?", re.IGNORECASE)
_LIMIT_RE = re.compile(r"usage.?limit|rate.?limit|\b429\b|too many requests|quota|resource.?exhausted|tokens? per (?:minute|day)|requests? per (?:minute|day)", re.IGNORECASE)
_BUSY_RE = re.compile(r"overloaded|\b529\b|\b503\b|service unavailable|at capacity", re.IGNORECASE)
_AUTH_RE = re.compile(r"\b40[13]\b|unauthori[sz]ed|forbidden|invalid[_ ](?:x-)?api[_ -]?key|not signed in|token (?:has )?expired", re.IGNORECASE)
_MISSING_RE = re.compile(r"\b404\b|model[_ ]not[_ ]found|does not exist|no such model|unknown model|unsupported model", re.IGNORECASE)
_DOWN_RE = re.compile(r"ECONNREFUSED|ENOTFOUND|ETIMEDOUT|ECONNRESET|fetch failed|network error|\b50[024]\b|bad gateway|gateway time-?out|internal server error", re.IGNORECASE)


def _unit_seconds(unit: str) -> float:
    u = unit.lower()
    if u.startswith("h"):
        return HOUR_S
    if u.startswith("ms") or u.startswith("milli"):
        return 0.001
    if u.startswith("m"):
        return MIN_S
    return 1.0


def _reset_at(text: str, now: float, retry_after: float | str | None = None) -> float | None:
    if retry_after is not None and str(retry_after).strip():
        try:
            return now + float(retry_after)
        except ValueError:
            pass
    m = re.search(r"try again in (\d+(?:\.\d+)?)\s*(ms|milliseconds?|s|secs?|seconds?|m|mins?|minutes?|h|hrs?|hours?)\b", text, re.IGNORECASE)
    if m:
        return now + float(m.group(1)) * _unit_seconds(m.group(2))
    m = re.search(r"retry[- ]after[:=\s]+(\d+)", text, re.IGNORECASE)
    if m:
        return now + float(m.group(1))
    m = re.search(r"resets?\s+in\s+(\d+(?:\.\d+)?)\s*(h|hrs?|hours?|m|mins?|minutes?)\b", text, re.IGNORECASE)
    if m:
        return now + float(m.group(1)) * _unit_seconds(m.group(2))
    m = re.search(r"resets?\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text, re.IGNORECASE)
    if m and (m.group(2) or m.group(3) or int(m.group(1)) > 12):
        hr = int(m.group(1))
        minute = int(m.group(2) or 0)
        ap = (m.group(3) or "").lower()
        if hr <= 24 and minute < 60:
            if ap == "pm" and hr < 12:
                hr += 12
            if ap == "am" and hr == 12:
                hr = 0
            dt = datetime.fromtimestamp(now).replace(hour=hr % 24, minute=minute, second=0, microsecond=0)
            if dt.timestamp() <= now:
                dt += timedelta(days=1)
            return dt.timestamp()
    return None


def limit_from(err: Any, now: float | None = None, retry_after: float | str | None = None) -> dict[str, Any] | None:
    """Classify an error into `{kind, until}` or None if not a cooldown error."""
    t = time.time() if now is None else now
    text = str(err or "")
    if not text:
        return None
    if _CREDIT_RE.search(text):
        kind = "credit"
    elif _LIMIT_RE.search(text):
        kind = "limit"
    elif _BUSY_RE.search(text):
        kind = "busy"
    elif _AUTH_RE.search(text):
        kind = "auth"
    elif _MISSING_RE.search(text):
        kind = "missing"
    elif _DOWN_RE.search(text):
        kind = "down"
    else:
        return None
    at = _reset_at(text, t, retry_after=retry_after) or (t + COOLDOWN_SECONDS[kind])
    clamped = min(t + 24 * HOUR_S, max(t + 30.0, at))
    return {"kind": kind, "until": clamped}


def until_words(ts: float, now: float | None = None) -> str:
    t = time.time() if now is None else now
    dt = datetime.fromtimestamp(ts)
    cur = datetime.fromtimestamp(t)
    h12 = dt.hour % 12 or 12
    ampm = "am" if dt.hour < 12 else "pm"
    clock = f"{h12}:{dt.minute:02d} {ampm}"
    return clock if dt.date() == cur.date() else f"tomorrow {clock}"


class ModelLimits:
    def __init__(self, now_fn: Callable[[], float] = time.time):
        self._now = now_fn
        self._until: dict[str, float] = {}
        self._kinds: dict[str, str] = {}

    def _prune(self) -> None:
        t = self._now()
        expired = [k for k, v in self._until.items() if v <= t]
        for k in expired:
            self._until.pop(k, None)
            self._kinds.pop(k, None)

    def mark(self, key: str, until_ts: float, kind: str = "limit") -> None:
        if until_ts >= self._until.get(key, 0.0):
            self._until[key] = until_ts
            self._kinds[key] = kind

    def is_limited(self, key: str) -> bool:
        self._prune()
        return key in self._until

    def until(self, key: str) -> float | None:
        self._prune()
        return self._until.get(key)

    def kind(self, key: str) -> str | None:
        self._prune()
        return self._kinds.get(key)

    def clear(self, key: str) -> None:
        self._until.pop(key, None)
        self._kinds.pop(key, None)


def first_free(order: Iterable[dict[str, str]], limits: ModelLimits) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    """Return `(first_available_pick, skipped_picks)` deduplicated by spec."""
    seen: set[str] = set()
    skipped: list[dict[str, str]] = []
    for pick in order:
        spec = pick.get("spec", "")
        if not spec or spec in seen:
            continue
        seen.add(spec)
        if limits.is_limited(pick.get("provider", "")) or limits.is_limited(spec):
            skipped.append(pick)
            continue
        return pick, skipped
    return None, skipped
