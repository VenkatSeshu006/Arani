"""Tests for core.trace.TraceRecorder and summary CLI."""

from __future__ import annotations

import json

from core.trace import TraceRecorder, set_active_recorder, summarize_latest_task


def test_trace_nesting_jsonl_format_and_no_arg_leak(tmp_path):
    rec = TraceRecorder(trace_dir=tmp_path, task_id="task-123")
    tok = set_active_recorder(rec)
    try:
        rec.start("Orchestrator")
        rec.llm_call(tokens_in=100, tokens_out=40, seconds=0.2)
        rec.start("DeveloperAgent", parent="Orchestrator")
        rec.tool_call("safe_write_file")
        rec.llm_call(tokens_in=250, tokens_out=80, seconds=0.5)
        child_row = rec.end("completed")
        parent_row = rec.end("completed")
    finally:
        set_active_recorder(tok.old_value if tok.old_value is not tok.MISSING else None)

    assert child_row["parent"] == "Orchestrator"
    assert parent_row["parent"] is None
    files = list(tmp_path.glob("*.jsonl"))
    assert len(files) == 1
    lines = [json.loads(l) for l in files[0].read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(lines) == 2
    required_keys = {"task_id", "agent", "parent", "status", "llm_calls", "tokens_in", "tokens_out", "seconds", "tools_used"}
    for row in lines:
        assert required_keys.issubset(row.keys())
    assert lines[0]["tools_used"] == ["safe_write_file"]
    assert "content" not in files[0].read_text(encoding="utf-8")

    summary = summarize_latest_task(tmp_path)
    assert "Task task-123" in summary
    assert "DeveloperAgent" in summary
    assert "Orchestrator" in summary
