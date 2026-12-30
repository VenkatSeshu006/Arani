"""Lightweight always-on per-task agent execution trace recorder."""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading
import time
import uuid
from typing import Any


_ACTIVE_RECORDER: contextvars.ContextVar["TraceRecorder | None"] = contextvars.ContextVar(
    "arani_active_trace_recorder", default=None
)
_WRITE_LOCK = threading.Lock()


@dataclass
class _TraceSpan:
    task_id: str
    agent: str
    parent: str | None
    started_at: float = field(default_factory=time.monotonic)
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    tools_used: list[str] = field(default_factory=list)


class TraceRecorder:
    """Records one JSONL line per agent invocation without capturing arguments or file contents."""

    def __init__(self, trace_dir: str | Path = "data/traces", task_id: str | None = None):
        self.trace_dir = Path(trace_dir)
        self.default_task_id = task_id or uuid.uuid4().hex[:12]
        self._stack: list[_TraceSpan] = []
        self._lock = threading.Lock()

    def start(
        self,
        agent: str,
        parent: str | None = None,
        *,
        task_id: str | None = None,
    ) -> _TraceSpan:
        with self._lock:
            resolved_parent = parent if parent is not None else (self._stack[-1].agent if self._stack else None)
            resolved_tid = task_id or (self._stack[-1].task_id if self._stack else self.default_task_id)
            span = _TraceSpan(
                task_id=str(resolved_tid),
                agent=str(agent),
                parent=str(resolved_parent) if resolved_parent else None,
            )
            self._stack.append(span)
            return span

    def llm_call(self, tokens_in: int = 0, tokens_out: int = 0, seconds: float = 0.0) -> None:
        with self._lock:
            if not self._stack:
                return
            span = self._stack[-1]
            span.llm_calls += 1
            span.tokens_in += max(0, int(tokens_in))
            span.tokens_out += max(0, int(tokens_out))

    def tool_call(self, tool_name: str) -> None:
        """Record only the tool name — never arguments or file contents."""
        with self._lock:
            if not self._stack:
                return
            self._stack[-1].tools_used.append(str(tool_name))

    def end(self, status: str = "completed") -> dict[str, Any] | None:
        with self._lock:
            if not self._stack:
                return None
            span = self._stack.pop()
        elapsed = round(max(0.0, time.monotonic() - span.started_at), 4)
        record = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "type": "trace",
            "task_id": span.task_id,
            "agent": span.agent,
            "parent": span.parent,
            "status": str(status),
            "llm_calls": span.llm_calls,
            "tokens_in": span.tokens_in,
            "tokens_out": span.tokens_out,
            "seconds": elapsed,
            "tools_used": list(span.tools_used),
        }
        self._write_record(record)
        return record

    def _write_record(self, record: dict[str, Any]) -> None:
        if self is _DEFAULT_RECORDER and os.environ.get("PYTEST_CURRENT_TEST"):
            return
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        out_path = self.trace_dir / f"{day}.jsonl"
        line = json.dumps(record, ensure_ascii=False)
        with _WRITE_LOCK:
            self.trace_dir.mkdir(parents=True, exist_ok=True)
            with out_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")


_DEFAULT_RECORDER = TraceRecorder()


def get_active_recorder() -> TraceRecorder:
    rec = _ACTIVE_RECORDER.get()
    return rec if rec is not None else _DEFAULT_RECORDER


def set_active_recorder(recorder: TraceRecorder | None) -> contextvars.Token:
    return _ACTIVE_RECORDER.set(recorder)


def summarize_latest_task(trace_dir: str | Path = "data/traces") -> str:
    """Return per-agent totals for the latest task_id in the newest trace file."""
    root = Path(trace_dir)
    files = sorted(root.glob("*.jsonl")) if root.is_dir() else []
    if not files:
        return "No trace files found."
    latest_file = files[-1]
    rows: list[dict[str, Any]] = []
    for raw in latest_file.read_text(encoding="utf-8", errors="replace").splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            rows.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    if not rows:
        return f"No trace records in {latest_file}."
    latest_tid = rows[-1].get("task_id")
    task_rows = [r for r in rows if r.get("task_id") == latest_tid]
    totals: dict[str, dict[str, Any]] = {}
    for r in task_rows:
        ag = str(r.get("agent", "unknown"))
        agg = totals.setdefault(ag, {"llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0, "runs": 0})
        agg["runs"] += 1
        agg["llm_calls"] += int(r.get("llm_calls", 0))
        agg["tokens_in"] += int(r.get("tokens_in", 0))
        agg["tokens_out"] += int(r.get("tokens_out", 0))
        agg["seconds"] = round(agg["seconds"] + float(r.get("seconds", 0.0)), 4)
    lines = [f"Task {latest_tid} ({latest_file.name}):"]
    for ag, agg in totals.items():
        lines.append(
            f"- {ag}: runs={agg['runs']}, llm_calls={agg['llm_calls']}, "
            f"tokens_in={agg['tokens_in']}, tokens_out={agg['tokens_out']}, seconds={agg['seconds']:.2f}s"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "summary"
    if cmd == "summary":
        print(summarize_latest_task())
    else:
        print(f"Unknown command: {cmd}. Usage: python -m core.trace summary")
        sys.exit(1)
