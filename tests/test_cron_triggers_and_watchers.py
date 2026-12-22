"""Tests for CommandTriggerRunner, Gmail/IMAP email watchers, and headless script cron jobs."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import json
import sys
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from api.app import app
from core.scheduler.engine import SchedulerEngine
from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from core.scheduler.triggers import CommandTriggerRunner
from integrations.channels.email_watcher import IMAPWatcher, parse_gmail_pubsub_payload


BASE = datetime(2030, 1, 1, 10, 0, tzinfo=timezone.utc)
BASE_ISO = BASE.isoformat()


# ---------------------------------------------------------------------------
# CommandTriggerRunner
# ---------------------------------------------------------------------------


def test_command_trigger_runner_fails_closed_when_unapproved():
    runner = CommandTriggerRunner()
    with pytest.raises(PermissionError):
        runner.watch_on_exit([sys.executable, "-c", "print('hi')"], approved=False)
    with pytest.raises(PermissionError):
        runner.watch_stream([sys.executable, "-c", "print('hi')"], approved=False)


def test_command_trigger_runner_watch_on_exit_succeeds_when_approved():
    hub = MagicMock()
    runner = CommandTriggerRunner(gateway_hub=hub)
    events: list[dict] = []

    thread = runner.watch_on_exit(
        [sys.executable, "-c", "print('hello_exit')"],
        topic="test.exit",
        approved=True,
        callback=events.append,
    )
    thread.join(timeout=10)
    assert not thread.is_alive()

    assert len(events) == 1
    event = events[0]
    assert event["returncode"] == 0
    assert "hello_exit" in event["stdout"]
    assert event["topic"] == "test.exit"
    hub.fire_trigger.assert_called_once_with("command", "test.exit", event)


def test_command_trigger_runner_watch_stream_succeeds_when_approved():
    hub = MagicMock()
    runner = CommandTriggerRunner(gateway_hub=hub)
    events: list[dict] = []

    proc, thread = runner.watch_stream(
        [sys.executable, "-c", "for i in range(5): print(f'line-{i}')"],
        topic="test.stream",
        batch_lines=2,
        approved=True,
        callback=events.append,
    )
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert proc.returncode == 0

    all_lines = [line for ev in events for line in ev["lines"]]
    assert all_lines == ["line-0", "line-1", "line-2", "line-3", "line-4"]
    assert events[-1]["eof"] is True
    assert events[-1]["returncode"] == 0
    assert hub.fire_trigger.call_count == len(events)


# ---------------------------------------------------------------------------
# Gmail Pub/Sub parser & webhook endpoint
# ---------------------------------------------------------------------------


def _encode_pubsub(obj: object, *, urlsafe: bool = False) -> dict:
    raw = json.dumps(obj).encode("utf-8")
    b64 = (base64.urlsafe_b64encode(raw) if urlsafe else base64.b64encode(raw)).decode("ascii")
    return {"message": {"data": b64, "messageId": "msg-1"}}


def test_parse_gmail_pubsub_payload_valid():
    payload = _encode_pubsub({"emailAddress": "user@example.com", "historyId": "12345"})
    decoded = parse_gmail_pubsub_payload(payload)
    assert decoded == {"emailAddress": "user@example.com", "historyId": "12345"}

    urlsafe_payload = _encode_pubsub({"k": "v+/="}, urlsafe=True)
    assert parse_gmail_pubsub_payload(urlsafe_payload) == {"k": "v+/="}


@pytest.mark.parametrize(
    "bad_payload",
    [
        {},
        {"message": "not-a-dict"},
        {"message": {}},
        {"message": {"data": "   "}},
        {"message": {"data": "!!!not-base64!!!"}},
        {"message": {"data": base64.b64encode(b"not-json").decode("ascii")}},
        {"message": {"data": base64.b64encode(b"[1, 2, 3]").decode("ascii")}},
    ],
)
def test_parse_gmail_pubsub_payload_invalid_raises_value_error(bad_payload):
    with pytest.raises(ValueError):
        parse_gmail_pubsub_payload(bad_payload)


def test_gmail_webhook_endpoint_returns_200_on_valid_and_400_on_invalid():
    client = TestClient(app)

    valid_body = _encode_pubsub({"emailAddress": "bot@example.com", "historyId": "999"})
    resp_ok = client.post("/api/v1/webhooks/gmail", json=valid_body)
    assert resp_ok.status_code == 200
    data = resp_ok.json()
    assert data["source"] == "gmail"
    assert data["topic"] == "gmail.pubsub"
    assert "matched_rules" in data
    assert "outcomes" in data

    resp_bad = client.post("/api/v1/webhooks/gmail", json={"message": {"data": "not-valid-b64"}})
    assert resp_bad.status_code == 400


# ---------------------------------------------------------------------------
# IMAPWatcher
# ---------------------------------------------------------------------------


def test_imap_watcher_poll_once_fails_closed():
    disabled = IMAPWatcher(
        host="imap.example.com",
        user="u@example.com",
        password="secret",
        allow_network=False,
    )
    assert disabled.poll_once() == []

    missing_creds = IMAPWatcher(host="", user="", password="", allow_network=True)
    assert missing_creds.poll_once() == []

    partial_creds = IMAPWatcher(host="imap.example.com", user="u@example.com", password="", allow_network=True)
    assert partial_creds.poll_once() == []


# ---------------------------------------------------------------------------
# SchedulerEngine headless script cron payload
# ---------------------------------------------------------------------------


def test_scheduler_engine_script_payload_fails_closed_when_unapproved(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    executor = MagicMock(return_value="should-not-run")
    engine = SchedulerEngine(store, executor=executor, clock=lambda: BASE)

    job_missing = ScheduledJob(
        name="script-missing-approval",
        task="print('no')",
        run_at=BASE_ISO,
        metadata={"payload_type": "script"},
    )
    job_false = ScheduledJob(
        name="script-false-approval",
        task="print('no')",
        run_at=BASE_ISO,
        metadata={"payload_type": "script", "approved": False},
    )
    engine.add_job(job_missing)
    engine.add_job(job_false)

    outcomes = engine.run_pending()
    assert len(outcomes) == 2
    assert all(o["status"] == "failed" for o in outcomes)
    assert all("approved=True" in o["error"] for o in outcomes)
    executor.assert_not_called()


def test_scheduler_engine_script_payload_runs_headless_when_approved(tmp_path):
    store = SchedulerStore(tmp_path / "scheduler.db")
    executor = MagicMock(return_value="should-not-run")
    engine = SchedulerEngine(store, executor=executor, clock=lambda: BASE)

    job = ScheduledJob(
        name="script-approved",
        task="print('headless_ok')",
        run_at=BASE_ISO,
        metadata={"payload_type": "script", "approved": True, "sandbox": "host"},
    )
    engine.add_job(job)

    outcomes = engine.run_pending()
    assert len(outcomes) == 1
    assert outcomes[0]["status"] == "completed"
    assert outcomes[0]["result"] == "headless_ok"
    executor.assert_not_called()


def test_nl_cron_weekly_daily_anchor_prune_and_search_variants(tmp_path):
    from datetime import datetime, timedelta, timezone
    from core.scheduler.nl_cron import parse_natural_schedule
    from tools.web_intelligence import WebIntelligence

    mon = parse_natural_schedule("every Monday at 9")
    assert mon["schedule_type"] == "cron"
    assert mon["cron_expression"] == "0 9 * * 1"
    assert parse_natural_schedule("daily")["cron_expression"] == "0 9 * * *"
    assert parse_natural_schedule("weekly")["cron_expression"] == "0 9 * * 1"
    assert parse_natural_schedule("monthly")["cron_expression"] == "0 9 1 * *"

    store = SchedulerStore(tmp_path / "sched.db")
    t0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    job = ScheduledJob(
        name="daily-anchor",
        task="ping",
        schedule_type="interval",
        interval_seconds=86400,
        run_at=t0.isoformat(),
        next_run=t0.isoformat(),
        created_at=t0.isoformat(),
    )
    store.save_job(job)
    # Finished 2 minutes after 09:00 -> next_run stays anchored at 09:00 next day!
    finished = store.finish_job(job, t0 + timedelta(minutes=2), success=True, result="ok")
    assert finished.next_run == (t0 + timedelta(days=1)).isoformat()

    old_eid = store.start_execution(job, started_at=t0 - timedelta(days=45))
    store.finish_execution(old_eid, finished_at=t0 - timedelta(days=45), status="completed")
    assert store.prune_execution_history(max_age_days=30, now=t0) == 1

    variants = WebIntelligence.search_variants("search for amazons new llm that has around 1 trillion parameters")
    assert variants[0] == "amazons new llm that has around 1 trillion parameters"
    assert variants[1] == "amazons new llm 1 trillion parameters"
