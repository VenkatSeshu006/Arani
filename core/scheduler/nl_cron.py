"""Deterministic natural-language & cron-like schedule parser for Arani."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re


def parse_natural_schedule(expression: str, now: datetime | None = None) -> dict:
    """Parse natural-language timing or 5-field interval cron into scheduler fields.

    Supports forms like:
      - "every 15 minutes" / "every 2 hours" / "every 30 seconds"
      - "hourly" / "daily at 09:30" / "every day at 18:00" / "every morning at 9am"
      - "in 10 minutes" / "in 2 hours" / "in 45 seconds"
      - "*/15 * * * *" or "0 */2 * * *" (mapped cleanly to interval_seconds)
    """
    raw = " ".join(str(expression or "").strip().split())
    if not raw:
        raise ValueError("Schedule expression cannot be empty.")

    lower = raw.lower()
    ref_local = now or datetime.now().astimezone()
    if ref_local.tzinfo is None:
        ref_local = ref_local.replace(tzinfo=timezone.utc)

    # 1. Cron shorthand ("*/N * * * *" -> interval minutes, "0 */N * * *" -> interval hours)
    cron_min = re.fullmatch(r"\*/(\d+)\s+\*\s+\*\s+\*\s+\*", lower)
    if cron_min:
        minutes = max(1, int(cron_min.group(1)))
        return {
            "schedule_type": "interval",
            "interval_seconds": minutes * 60,
            "run_at": None,
            "cron_label": f"Every {minutes} min ({raw})",
        }

    cron_hr = re.fullmatch(r"0\s+\*/(\d+)\s+\*\s+\*\s+\*", lower)
    if cron_hr:
        hours = max(1, int(cron_hr.group(1)))
        return {
            "schedule_type": "interval",
            "interval_seconds": hours * 3600,
            "run_at": None,
            "cron_label": f"Every {hours} hr ({raw})",
        }

    # 2. Interval phrases: "every 15 minutes", "hourly", "daily"
    if lower in {"hourly", "every hour"}:
        return {
            "schedule_type": "interval",
            "interval_seconds": 3600,
            "run_at": None,
            "cron_label": "Hourly",
        }

    every_match = re.fullmatch(
        r"every\s+(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)",
        lower,
    )
    if every_match:
        amount = int(every_match.group(1))
        if amount <= 0:
            raise ValueError("Interval must be positive.")
        unit = every_match.group(2)
        if unit.startswith("s"):
            seconds = max(10, amount)
        elif unit.startswith("m"):
            seconds = amount * 60
        elif unit.startswith("h"):
            seconds = amount * 3600
        else:
            seconds = amount * 86400
        return {
            "schedule_type": "interval",
            "interval_seconds": seconds,
            "run_at": None,
            "cron_label": f"Every {amount} {unit}",
        }

    # 3. Daily at clock time: "daily at 9am", "every day at 18:30", "every morning at 9:15am"
    daily_match = re.fullmatch(
        r"(?:daily|every\s+(?:day|morning|evening|night))\s+at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?",
        lower,
    )
    if daily_match:
        hour = int(daily_match.group(1))
        minute = int(daily_match.group(2) or 0)
        ampm = daily_match.group(3)
        if ampm and not 1 <= hour <= 12:
            raise ValueError("Invalid 12-hour time.")
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("Invalid clock time in daily schedule.")
        first_run = ref_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if first_run <= ref_local:
            first_run += timedelta(days=1)
        return {
            "schedule_type": "interval",
            "interval_seconds": 86400,
            "run_at": first_run.astimezone(timezone.utc).isoformat(),
            "cron_label": f"Daily at {hour:02d}:{minute:02d}",
        }

    # 4. Relative one-shot: "in 10 minutes", "in 45 seconds", "in 2 hours"
    in_match = re.fullmatch(
        r"in\s+(\d+)\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours|d|day|days)",
        lower,
    )
    if in_match:
        amount = int(in_match.group(1))
        if amount <= 0:
            raise ValueError("Delay must be positive.")
        unit = in_match.group(2)
        if unit.startswith("s"):
            delta = timedelta(seconds=amount)
        elif unit.startswith("m"):
            delta = timedelta(minutes=amount)
        elif unit.startswith("h"):
            delta = timedelta(hours=amount)
        else:
            delta = timedelta(days=amount)
        run_dt = (ref_local + delta).astimezone(timezone.utc)
        return {
            "schedule_type": "once",
            "interval_seconds": None,
            "run_at": run_dt.isoformat(),
            "cron_label": f"Once in {amount} {unit}",
        }

    clock = re.fullmatch(r"(today\s+)?at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", lower)
    if clock:
        today, hours, minutes, period = clock.groups()
        hour, minute = int(hours), int(minutes or 0)
        if minute > 59 or hour > 23 or (period and not 1 <= hour <= 12):
            raise ValueError("Invalid reminder time.")
        if period:
            hour = hour % 12 + (12 if period == "pm" else 0)
        due = ref_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        # A spoken single hour without a period means the next occurrence.
        if due <= ref_local and not period and minutes is None and 1 <= hour <= 11 and not hours.startswith("0"):
            due += timedelta(hours=12)
        if due <= ref_local:
            if today:
                raise ValueError("That time has already passed today.")
            due = due.replace(hour=hour) + timedelta(days=1)
        return {
            "schedule_type": "once",
            "interval_seconds": None,
            "run_at": due.astimezone(timezone.utc).isoformat(),
            "cron_label": f"Once at {due:%H:%M}",
        }

    # 5. Relative "tomorrow [morning|afternoon|evening|night] [at] [HH[:MM][am|pm]]"
    embedded = re.fullmatch(r".*?remind me (tomorrow.*?) to .+", lower)
    if embedded:
        lower = embedded.group(1)
    tom_match = re.fullmatch(
        r"\btomorrow(?:\s+(morning|afternoon|evening|night))?(?:\s+(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?\b",
        lower,
    )
    if tom_match:
        part, hr_s, min_s, ap = tom_match.groups()
        if hr_s is not None:
            hour, minute = int(hr_s), int(min_s or 0)
            if ap and not 1 <= hour <= 12:
                raise ValueError("Invalid 12-hour time.")
            if not ap and part in {"afternoon", "evening", "night"} and 1 <= hour < 12:
                hour += 12
            if ap == "pm" and hour < 12:
                hour += 12
            elif ap == "am" and hour == 12:
                hour = 0
        else:
            hour, minute = {"morning": (9, 0), "afternoon": (14, 0), "evening": (18, 0), "night": (21, 0)}.get(part or "morning", (9, 0))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("Invalid clock time in tomorrow schedule.")
        run_dt = (ref_local + timedelta(days=1)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        return {
            "schedule_type": "once",
            "interval_seconds": None,
            "run_at": run_dt.astimezone(timezone.utc).isoformat(),
            "cron_label": f"Tomorrow at {hour:02d}:{minute:02d}",
        }

    # 6. Weekly / Monthly / plain "daily" / general 5-field cron via croniter
    if lower in {"daily", "every day"}:
        return _cron_result("0 9 * * *", ref_local, "Daily at 09:00")
    if lower in {"weekly", "every week"}:
        return _cron_result("0 9 * * 1", ref_local, "Weekly (Mon 09:00)")
    if lower in {"monthly", "every month"}:
        return _cron_result("0 9 1 * *", ref_local, "Monthly (1st 09:00)")

    _WEEKDAYS = {
        "sunday": 0, "sun": 0, "monday": 1, "mon": 1, "tuesday": 2, "tue": 2,
        "wednesday": 3, "wed": 3, "thursday": 4, "thu": 4, "friday": 5, "fri": 5,
        "saturday": 6, "sat": 6,
    }
    weekly_match = re.fullmatch(
        r"every\s+(sunday|sun|monday|mon|tuesday|tue|wednesday|wed|thursday|thu|friday|fri|saturday|sat)"
        r"(?:\s+at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?",
        lower,
    )
    if weekly_match:
        day_num = _WEEKDAYS[weekly_match.group(1)]
        hour = int(weekly_match.group(2) or 9)
        minute = int(weekly_match.group(3) or 0)
        ampm = weekly_match.group(4)
        if ampm and not 1 <= hour <= 12:
            raise ValueError("Invalid 12-hour time.")
        if ampm == "pm" and hour < 12:
            hour += 12
        elif ampm == "am" and hour == 12:
            hour = 0
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError("Invalid clock time in weekly schedule.")
        return _cron_result(f"{minute} {hour} * * {day_num}", ref_local, f"Weekly ({weekly_match.group(1).title()} {hour:02d}:{minute:02d})")

    if len(lower.split()) == 5:
        from croniter import croniter
        if croniter.is_valid(raw):
            return _cron_result(raw, ref_local, f"Cron ({raw})")

    raise ValueError(
        "Unrecognized schedule format. Try 'every 15 minutes', 'daily at 09:00', 'every Monday at 9', 'in 10 minutes', or '*/15 * * * *'."
    )


def _cron_result(expr: str, ref_local: datetime, label: str) -> dict:
    from croniter import croniter
    next_dt = croniter(expr, ref_local).get_next(datetime)
    return {
        "schedule_type": "cron",
        "interval_seconds": None,
        "cron_expression": expr,
        "run_at": next_dt.astimezone(timezone.utc).isoformat(),
        "cron_label": label,
    }
