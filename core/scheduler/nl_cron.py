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
    calendar = re.fullmatch(
        r"(?:every (?P<days>[a-z, ]+?)|(?P<group>weekdays|weekends)|"
        r"(?:monthly on|every month on) (?:the )?(?P<date>\d{1,2})(?:st|nd|rd|th)?)"
        r"(?: at (\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?", lower)
    if calendar:
        days, group, date, hh, mm, period = calendar.groups()
        hour, minute = int(hh or 9), int(mm or 0)
        if hour > 23 or minute > 59 or (period and not 1 <= hour <= 12):
            raise ValueError("Invalid routine time.")
        if period:
            hour = hour % 12 + (12 if period == "pm" else 0)
        day_spec = days or group
        if date:
            if not 1 <= int(date) <= 31:
                raise ValueError("Invalid day of month.")
            fields = f"{int(date)} * *" if int(date) < 29 else f"28-31 * *"
            label = f"Monthly on {int(date)}"
        else:
            if day_spec in {"weekday", "weekdays"}:
                mask = "1-5"
            elif day_spec in {"weekend", "weekends"}:
                mask = "0,6"
            else:
                names = re.split(r",\s*(?:and )?| and ", day_spec)
                if any(name not in _WEEKDAYS for name in names):
                    raise ValueError("Unknown day of week.")
                mask = ",".join(map(str, sorted({_WEEKDAYS[name] for name in names})))
            fields = f"* * {mask}"
            label = f"Weekly ({day_spec.title()})"
        return _cron_result(f"{minute} {hour} {fields}", ref_local, f"{label} {hour:02}:{minute:02}", month_day=int(date) if date and int(date) > 28 else None)

    window = re.fullmatch(r"every (\d+) minutes? between (\d{1,2}):(\d\d) and (\d{1,2}):(\d\d)(?: on (weekdays|weekends))?", lower)
    if window:
        step, h1, m1, h2, m2 = map(int, window.groups()[:5])
        start, end = h1 * 60 + m1, h2 * 60 + m2
        if not (1 <= step <= 1440 and max(m1, m2) < 60 and start < end <= 1440):
            raise ValueError("Use an increasing time range within one day.")
        days = {"weekdays": "1-5", "weekends": "0,6"}.get(window[6], "*")
        return _cron_result(f"{m1} {h1} * * {days}", ref_local, raw, [start, end, step])

    if len(lower.split()) == 5:
        from croniter import croniter
        if croniter.is_valid(raw):
            return _cron_result(raw, ref_local, f"Cron ({raw})")

    raise ValueError(
        "Unrecognized schedule format. Try 'every 15 minutes', 'daily at 09:00', 'every Monday at 9', 'in 10 minutes', or '*/15 * * * *'."
    )


def next_calendar(expr, local, metadata):
    import calendar
    from croniter import croniter
    if window := metadata.get("minute_window"):
        start, end, step = window
        if not 0 <= start < end <= 1440 or not 1 <= step <= 1440:
            raise ValueError("Invalid minute window")
        days = expr.split()[-1]
        for offset in range(8):
            day = local + timedelta(days=offset)
            if days != "*" and (day.weekday() < 5) != (days == "1-5"):
                continue
            for minute in range(start, min(1439, end) + 1, step):
                candidate = day.replace(hour=minute // 60, minute=minute % 60, second=0, microsecond=0, fold=0)
                if candidate.timestamp() > local.timestamp():
                    return candidate
        raise ValueError("Invalid interval window")
    iterator = croniter(expr, local)
    for _ in range(8):
        candidate = iterator.get_next(datetime)
        day = metadata.get("calendar_month_day")
        if not day or candidate.day == min(day, calendar.monthrange(candidate.year, candidate.month)[1]):
            return candidate
    raise ValueError("Invalid monthly routine")


def _cron_result(expr, ref_local, label, window=None, month_day=None):
    metadata = {}
    if window:
        metadata["minute_window"] = window
    if month_day:
        metadata["calendar_month_day"] = month_day
    next_dt = next_calendar(expr, ref_local, metadata)
    return {
        "calendar_metadata": metadata,
        "schedule_type": "cron",
        "interval_seconds": None,
        "cron_expression": expr,
        "timezone": getattr(ref_local.tzinfo, "key", None) or ref_local.strftime("%z"),
        "run_at": next_dt.astimezone(timezone.utc).isoformat(),
        "cron_label": label,
    }


def cron_zone(name):
    """Restore a saved IANA zone or a numeric offset from a fixed-offset clock."""
    if re.fullmatch(r"[+-]\d{4}", name):
        return datetime.strptime(name, "%z").tzinfo
    from zoneinfo import ZoneInfo
    return timezone.utc if name == "UTC" else ZoneInfo(name)
