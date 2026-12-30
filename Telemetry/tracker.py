"""Append-only local JSONL telemetry tracker with automatic failure mirroring and secret redaction."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from typing import Any


_DEFAULT_DIR = Path(__file__).resolve().parent
_SECRET_KEYS = ("token", "password", "api_key", "apikey", "secret", "authorization", "cookie", "key")
_FAILURE_STATUSES = {"failed", "error", "blocked", "escalated", "needs_review", "incomplete", "paused"}


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(k): ("[REDACTED]" if any(s in str(k).lower() for s in _SECRET_KEYS) else _redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value[:30]]
    if isinstance(value, str) and len(value) > 600:
        return value[:600] + "…"
    return value


def _telemetry_dir(root: str | Path | None = None) -> Path:
    if root is None:
        return _DEFAULT_DIR
    return Path(root) / "Telemetry"


def record_event(
    component: str,
    event: str,
    *,
    status: str = "ok",
    duration_ms: float = 0.0,
    error: str = "",
    detail: dict[str, Any] | None = None,
    root: str | Path | None = None,
) -> dict[str, Any]:
    """Append a structured event to Telemetry/events-YYYY-MM-DD.jsonl (and failures.jsonl on failure)."""
    now = datetime.now(timezone.utc)
    record: dict[str, Any] = {
        "at": now.isoformat(),
        "component": str(component or "arani"),
        "event": str(event or "unknown"),
        "status": str(status or "ok").lower(),
        "duration_ms": round(float(duration_ms or 0.0), 2),
    }
    if error:
        record["error"] = str(error)[:800]
    if detail:
        record["detail"] = _redact(detail)

    tdir = _telemetry_dir(root)
    # Avoid polluting production Telemetry/ with pytest runs even when callers pass arani_root explicitly.
    if os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            if tdir.resolve() == _DEFAULT_DIR.resolve():
                return record
        except OSError:
            return record

    try:
        tdir.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with (tdir / f"events-{now.strftime('%Y-%m-%d')}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(line)
        if record["status"] in _FAILURE_STATUSES or error:
            with (tdir / "failures.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(line)
    except OSError:
        pass
    return record


def summarize(root: str | Path | None = None, days: int = 7) -> dict[str, Any]:
    """Summarize recent telemetry events and highlight top failing components."""
    tdir = _telemetry_dir(root)
    if not tdir.is_dir():
        return {"total_events": 0, "total_failures": 0, "by_component": {}, "by_status": {}, "recent_failures": []}

    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, int(days)))
    by_component: Counter[str] = Counter()
    by_status: Counter[str] = Counter()
    failures: list[dict[str, Any]] = []
    total = 0

    for path in sorted(tdir.glob("events-*.jsonl")):
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw.strip():
                continue
            try:
                row = json.loads(raw)
                ts = datetime.fromisoformat(str(row.get("at", "")))
                if ts < cutoff:
                    continue
            except Exception:
                continue
            total += 1
            by_component[str(row.get("component", "unknown"))] += 1
            status = str(row.get("status", "ok"))
            by_status[status] += 1
            if status in _FAILURE_STATUSES or row.get("error"):
                failures.append(row)

    return {
        "total_events": total,
        "total_failures": len(failures),
        "by_component": dict(by_component.most_common()),
        "by_status": dict(by_status.most_common()),
        "recent_failures": failures[-15:],
    }


if __name__ == "__main__":
    print(json.dumps(summarize(), indent=2))
