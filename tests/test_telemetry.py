"""Tests for Telemetry activity and failure tracking."""

from __future__ import annotations

from Telemetry import record_event, summarize


def test_telemetry_records_redacts_mirrors_failures_and_summarizes(tmp_path):
    record_event(
        "pi_runtime",
        "tool_call",
        status="ok",
        duration_ms=12.4,
        detail={"tool": "web_search", "api_key": "secret-123"},
        root=tmp_path,
    )
    record_event(
        "notion_sync",
        "pull",
        status="failed",
        error="HTTP 401 Unauthorized",
        detail={"token": "ntn_live"},
        root=tmp_path,
    )

    failures_file = tmp_path / "Telemetry" / "failures.jsonl"
    assert failures_file.is_file()
    raw_failures = failures_file.read_text(encoding="utf-8")
    assert "HTTP 401 Unauthorized" in raw_failures
    assert "ntn_live" not in raw_failures
    assert "[REDACTED]" in raw_failures

    summary = summarize(root=tmp_path, days=7)
    assert summary["total_events"] == 2
    assert summary["total_failures"] == 1
    assert summary["by_component"]["notion_sync"] == 1
    assert summary["by_status"]["failed"] == 1


def test_sync_all_connectors_logs_to_telemetry(tmp_path, monkeypatch):
    from core.connector_sync import sync_all_connectors
    import core.crm.notion_sync as ns

    monkeypatch.setenv("NOTION_API_KEY", "ntn_test")
    monkeypatch.delenv("ARANI_IMAP_HOST", raising=False)
    monkeypatch.setattr(ns, "sync_crm_with_notion", lambda store, **kw: {"ok": False, "error": "Notion 502"})

    res = sync_all_connectors(tmp_path, allow_network=True)
    assert res["ok"] is False
    assert res["failed_count"] == 1
    assert any(r["connector"] == "notion" and r["status"] == "failed" for r in res["results"])

    summary = summarize(root=tmp_path, days=7)
    assert summary["total_failures"] == 1
    assert summary["by_component"]["connector_sync"] == 1
