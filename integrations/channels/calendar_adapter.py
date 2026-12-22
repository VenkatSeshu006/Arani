"""
Arani Calendar Adapter — pure-stdlib RFC 5545 `.ics` writer & fail-closed Google Calendar Bridge.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import uuid


def _escape_ics_text(value: str) -> str:
    """Escape text values according to RFC 5545 Section 3.3.11."""
    return (
        str(value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def _parse_iso_utc(start_iso: str) -> datetime:
    """Parse an ISO-8601 timestamp string and normalize it to UTC."""
    raw = str(start_iso or "").strip()
    if not raw:
        raise ValueError("start_iso must be a non-empty ISO-8601 timestamp.")
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def export_ics_event(
    title: str,
    start_iso: str,
    output_path: Path,
    duration_minutes: int = 30,
    description: str = "",
) -> Path:
    """Write a single-event RFC 5545 `.ics` calendar file using Python stdlib only."""
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("Event title must be non-empty.")
    if int(duration_minutes) <= 0:
        raise ValueError("duration_minutes must be a positive integer.")

    start_dt = _parse_iso_utc(start_iso)
    end_dt = start_dt + timedelta(minutes=int(duration_minutes))
    now_dt = datetime.now(timezone.utc)

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Arani//Calendar Adapter//EN",
        "CALSCALE:GREGORIAN",
        "BEGIN:VEVENT",
        f"UID:{uuid.uuid4()}@arani.local",
        f"DTSTAMP:{now_dt.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{_escape_ics_text(clean_title)}",
    ]
    if description:
        lines.append(f"DESCRIPTION:{_escape_ics_text(description)}")
    lines.extend(["END:VEVENT", "END:VCALENDAR"])

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return out


class GoogleCalendarBridge:
    """Fail-closed Google Calendar REST bridge requiring allow_network=True and ARANI_GCAL_TOKEN."""

    API_BASE = "https://www.googleapis.com/calendar/v3"

    def __init__(self, allow_network: bool = False):
        self.allow_network = bool(allow_network)

    def create_event(
        self,
        title: str,
        start_iso: str,
        duration_minutes: int = 30,
        description: str = "",
        calendar_id: str = "primary",
    ) -> dict[str, Any]:
        """Create a Google Calendar event if network is allowed and ARANI_GCAL_TOKEN is set."""
        if not self.allow_network:
            return {"created": False, "error": "Network access disabled (allow_network=False)."}

        token = os.environ.get("ARANI_GCAL_TOKEN", "").strip()
        if not token:
            return {"created": False, "error": "ARANI_GCAL_TOKEN environment variable is not set."}

        clean_title = str(title or "").strip()
        if not clean_title:
            return {"created": False, "error": "Event title must be non-empty."}

        try:
            start_dt = _parse_iso_utc(start_iso)
            end_dt = start_dt + timedelta(minutes=max(1, int(duration_minutes)))
        except ValueError as exc:
            return {"created": False, "error": str(exc)}

        payload = json.dumps(
            {
                "summary": clean_title,
                "description": str(description or ""),
                "start": {"dateTime": start_dt.isoformat()},
                "end": {"dateTime": end_dt.isoformat()},
            }
        ).encode("utf-8")

        cal = urllib.parse.quote(str(calendar_id or "primary"), safe="")
        req = urllib.request.Request(
            f"{self.API_BASE}/calendars/{cal}/events",
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return {"created": True, "event": data}
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, json.JSONDecodeError) as exc:
            return {"created": False, "error": str(exc)}
