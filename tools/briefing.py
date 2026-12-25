"""Morning briefing (4 AM rollover) and natural reminder snooze helpers."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

DAY_STARTS_HOUR = 4
SNOOZE_WINDOW_SECONDS = 30 * 60


def brief_day(now: datetime | None = None) -> str:
    """Return local day key YYYY-MM-DD rolling over at 4:00 AM."""
    dt = (now or datetime.now()) - timedelta(hours=DAY_STARTS_HOUR)
    return dt.strftime("%Y-%m-%d")


def build_morning_briefing(
    admin_tracker: Any,
    *,
    enabled: bool = True,
    last_day: str | None = None,
    by_voice: bool = True,
    now: datetime | None = None,
    user_name: str = "the user",
) -> dict[str, Any] | None:
    """Return a concise once-per-day briefing prompt grounded in Arani's AdminTracker."""
    if not enabled or not by_voice:
        return None
    dt = now or datetime.now()
    day = brief_day(dt)
    if last_day == day:
        return None

    items = []
    if admin_tracker is not None and hasattr(admin_tracker, "list_items"):
        try:
            items = [
                it for it in admin_tracker.list_items(limit=25)
                if it.get("status") != "done"
            ]
        except Exception:
            items = []

    summary_lines: list[str] = []
    for it in items[:8]:
        due = f" (due {it['due_at']})" if it.get("due_at") else ""
        summary_lines.append(f"- [{it.get('kind', 'item')}] {it.get('title', '')}{due}")

    items_block = "\n".join(summary_lines) if summary_lines else "- No open admin items recorded."
    note = (
        f"This is the first time {user_name} spoke to you today ({day}). "
        f"Start with a brief greeting and summarize what needs attention in 3 to 5 short sentences:\n"
        f"{items_block}\nThen answer what they just said."
    )
    return {"day": day, "note": note, "item_count": len(items)}


def snooze_until(
    until: str,
    *,
    due: datetime | None = None,
    now: datetime | None = None,
) -> datetime | None:
    """Parse natural snooze phrases ('tomorrow', 'tonight', 'in 10m', '15 minutes')."""
    base_now = now or datetime.now()
    s = str(until or "").strip().lower()
    if not s:
        return None
    if s in {"tomorrow", "tomorrow same time", "same time tomorrow"}:
        target = base_now + timedelta(days=1)
        hour = due.hour if due is not None else 9
        minute = due.minute if due is not None else 0
        return target.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if s == "tonight":
        target = base_now.replace(hour=20, minute=0, second=0, microsecond=0)
        if target <= base_now:
            target += timedelta(days=1)
        return target
    m = re.match(r"^(?:in\s+)?(\d+(?:\.\d+)?)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)$", s)
    if not m:
        return None
    amount = float(m.group(1))
    unit = m.group(2)[0]
    if unit == "s":
        delta = timedelta(seconds=amount)
    elif unit == "m":
        delta = timedelta(minutes=amount)
    elif unit == "h":
        delta = timedelta(hours=amount)
    else:
        delta = timedelta(days=amount)
    target = base_now + delta
    return target if target > base_now else None


def snooze_target(
    item_id: str | None,
    fired: list[dict[str, Any]],
    *,
    now_ts: float,
) -> str | None:
    """Return explicit ID or the latest item fired within the last 30 minutes."""
    if item_id:
        return item_id
    recent = [f for f in fired if now_ts - float(f.get("at", 0)) <= SNOOZE_WINDOW_SECONDS]
    if not recent:
        return None
    recent.sort(key=lambda f: float(f.get("at", 0)), reverse=True)
    return recent[0].get("id")
