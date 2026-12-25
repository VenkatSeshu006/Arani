from datetime import datetime
from pathlib import Path

from core.admin_tracker import AdminTracker
from tools.briefing import brief_day, build_morning_briefing, snooze_target, snooze_until
from tools.focus_mode import check_focus, find_distraction, parse_distractions, start_block
from tools.live_session import LiveSession
from tools.wake_word import WakeWord, clean_wake_name


def test_briefing_and_snooze(tmp_path: Path):
    assert brief_day(datetime(2026, 12, 25, 2, 0)) == "2026-12-24"
    assert brief_day(datetime(2026, 12, 25, 8, 0)) == "2026-12-25"

    tracker = AdminTracker(tmp_path / "admin.db")
    tracker.upsert_item(kind="bill", title="Electric bill", due_at="2026-12-26")

    b1 = build_morning_briefing(tracker, enabled=True, last_day=None, now=datetime(2026, 12, 25, 9, 0))
    assert b1 is not None and "Electric bill" in b1["note"]
    assert build_morning_briefing(tracker, enabled=True, last_day=b1["day"], now=datetime(2026, 12, 25, 10, 0)) is None

    now = datetime(2026, 12, 25, 9, 0)
    assert snooze_until("10 minutes", now=now) == datetime(2026, 12, 25, 9, 10)
    assert snooze_until("tonight", now=now) == datetime(2026, 12, 25, 20, 0)
    assert snooze_until("tomorrow", now=now) == datetime(2026, 12, 26, 9, 0)
    assert snooze_target(None, [{"id": "r1", "at": 900.0}], now_ts=1000.0) == "r1"


def test_focus_mode():
    assert parse_distractions("https://www.youtube.com/watch, Steam") == ["youtube.com", "Steam"]
    assert find_distraction({"app": "Chrome", "url": "https://www.youtube.com/watch?v=1"}) == "youtube.com"
    assert find_distraction({"app": "Arani", "title": "YouTube research"}) is None

    block = start_block(25, "coding", now=1000.0)
    assert check_focus(block, {"app": "Chrome", "url": "https://youtube.com"}, now=1020.0) == {}
    assert check_focus(block, {"app": "Chrome", "url": "https://youtube.com"}, now=1040.0) == {"nudge": "youtube.com"}
    assert check_focus(block, {"app": "VSCode"}, now=3000.0) == {"end": True}


def test_wake_word_and_live_session_fail_closed():
    ww = WakeWord()
    assert ww.match_rest("Hey Arani, open notepad") == "open notepad"
    assert ww.match_rest("Hi Ar ani what time is it") == "what time is it"
    assert ww.match_rest("Arani is great") is None

    assert clean_wake_name("siri")["ok"] is False
    assert clean_wake_name("bob")["ok"] is False
    assert clean_wake_name("Nova")["name"] == "Nova"
    assert ww.set_name("Nova") is True
    assert ww.match_rest("Hey Nova, summarize") == "summarize"

    events = []
    sess = LiveSession(emit=events.append, allow_network=False, api_key="abc")
    assert sess.start()["ok"] is False
    assert events[-1]["reason"] == "network"
