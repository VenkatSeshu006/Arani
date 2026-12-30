"""Unified lightweight telemetry for Arani (requests, LLM calls, tools, channels, errors).

Writes append-only JSONL events to `data/telemetry/<YYYY-MM-DD>.jsonl` (no args or file contents)
and provides fast aggregation via `summarize_telemetry()` or `python -m core.telemetry summary`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading
from typing import Any


_WRITE_LOCK = threading.Lock()


class TelemetryCollector:
    """Thread-safe JSONL event logger for Arani runtime telemetry."""

    def __init__(self, telemetry_dir: str | Path = "data/telemetry"):
        self.telemetry_dir = Path(telemetry_dir)

    def record(self, event_type: str, **fields: Any) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        payload: dict[str, Any] = {
            "ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "type": str(event_type),
        }
        for k, v in fields.items():
            if v is not None:
                payload[k] = v
        out_path = self.telemetry_dir / f"{now.strftime('%Y-%m-%d')}.jsonl"
        line = json.dumps(payload, ensure_ascii=False, default=str)
        try:
            with _WRITE_LOCK:
                self.telemetry_dir.mkdir(parents=True, exist_ok=True)
                with out_path.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
        except Exception:
            pass
        return payload


_DEFAULT_COLLECTOR = TelemetryCollector()


def record_telemetry(event_type: str, **fields: Any) -> dict[str, Any]:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        now = datetime.now(timezone.utc)
        payload: dict[str, Any] = {"ts": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "type": str(event_type)}
        for k, v in fields.items():
            if v is not None:
                payload[k] = v
        return payload
    return _DEFAULT_COLLECTOR.record(event_type, **fields)


def summarize_telemetry(telemetry_dir: str | Path = "data/telemetry") -> dict[str, Any]:
    """Aggregate the newest telemetry JSONL file into actionable metrics."""
    root = Path(telemetry_dir)
    files = sorted(root.glob("*.jsonl")) if root.is_dir() else []
    if not files:
        return {
            "file": None,
            "requests": 0,
            "by_channel": {},
            "by_intent": {},
            "by_lane": {},
            "by_status": {},
            "llm_calls": 0,
            "llm_errors": 0,
            "models": {},
            "recent_errors": [],
        }
    latest = files[-1]
    by_channel: dict[str, int] = {}
    by_intent: dict[str, int] = {}
    by_lane: dict[str, int] = {}
    by_status: dict[str, int] = {}
    models: dict[str, dict[str, Any]] = {}
    recent_errors: list[dict[str, Any]] = []
    requests = 0
    llm_calls = 0
    llm_errors = 0

    for raw in latest.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            row = json.loads(raw)
        except json.JSONDecodeError:
            continue
        etype = row.get("type")
        if etype == "request":
            requests += 1
            for bucket, key in ((by_channel, "channel"), (by_intent, "intent"), (by_lane, "lane"), (by_status, "status")):
                val = str(row.get(key) or "unknown")
                bucket[val] = bucket.get(val, 0) + 1
        elif etype == "llm_call":
            llm_calls += 1
            mname = str(row.get("model") or "unknown")
            m = models.setdefault(mname, {"calls": 0, "errors": 0, "tokens_in": 0, "tokens_out": 0, "ms": 0.0})
            m["calls"] += 1
            m["tokens_in"] += int(row.get("tokens_in") or 0)
            m["tokens_out"] += int(row.get("tokens_out") or 0)
            m["ms"] = round(m["ms"] + float(row.get("latency_ms") or 0.0), 1)
            if row.get("status") != "ok":
                llm_errors += 1
                m["errors"] += 1
                recent_errors.append({
                    "ts": row.get("ts"),
                    "model": mname,
                    "error": str(row.get("error_type") or "error"),
                })

    return {
        "file": latest.name,
        "requests": requests,
        "by_channel": by_channel,
        "by_intent": by_intent,
        "by_lane": by_lane,
        "by_status": by_status,
        "llm_calls": llm_calls,
        "llm_errors": llm_errors,
        "models": models,
        "recent_errors": recent_errors[-5:],
    }


def format_telemetry_report(telemetry_dir: str | Path = "data/telemetry") -> str:
    s = summarize_telemetry(telemetry_dir)
    if not s["file"]:
        return "No telemetry recorded yet."
    lines = [
        f"Arani Telemetry ({s['file']})",
        f"Requests: {s['requests']} | Channels: {s['by_channel']} | Intents: {s['by_intent']}",
        f"Lanes: {s['by_lane']} | Statuses: {s['by_status']}",
        f"LLM Calls: {s['llm_calls']} (errors={s['llm_errors']})",
    ]
    for mname, stats in s["models"].items():
        avg_ms = round(stats["ms"] / stats["calls"], 1) if stats["calls"] else 0.0
        lines.append(
            f"- {mname}: calls={stats['calls']}, errors={stats['errors']}, "
            f"tok_in={stats['tokens_in']}, tok_out={stats['tokens_out']}, avg_ms={avg_ms}"
        )
    if s["recent_errors"]:
        lines.append("Recent LLM errors: " + ", ".join(f"{e['model']}:{e['error']}" for e in s["recent_errors"]))
    return "\n".join(lines)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "summary"
    if cmd == "summary":
        print(format_telemetry_report())
    else:
        print(f"Unknown command: {cmd}. Usage: python -m core.telemetry summary")
        sys.exit(1)
