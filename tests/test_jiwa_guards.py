import pytest

from core.double_tap import DoubleTap
from core.input_guard import MovementWatcher, filter_idle_key_state, moved_during_action
from core.spoken_targets import ControlChoiceError, spoken_control
from security.email_send_guard import SentDrafts, email_answer, email_request, same_draft, verified_draft
from tools.pointer_glide import glide_points, page_wheel


def _make_draft(**overrides):
    tok = "a" * 64
    base = {
        "window": tok,
        "identity": "b" * 64,
        "fingerprint": "c" * 64,
        "sender": "alice@example.com",
        "recipients": ["bob@example.com"],
        "subject": "Quarterly update",
        "control": {"id": "d" * 64, "role": "button", "name": "Send", "x": 10, "y": 20, "width": 80, "height": 30},
    }
    base.update(overrides)
    return base


def test_spoken_control_disambiguation_and_stale_guard():
    items = [
        {"role": "button", "name": "Review", "x": 10, "y": 10, "left": 0, "top": 0, "w": 60, "h": 30, "target": {"window": "w1", "control": {"id": "c1"}}},
        {"role": "button", "name": "Review", "x": 200, "y": 10, "left": 180, "top": 0, "w": 60, "h": 30, "target": {"window": "w1", "control": {"id": "c2"}}},
    ]
    with pytest.raises(ControlChoiceError) as exc:
        spoken_control(items, "Review")
    assert exc.value.code == "AMBIGUOUS_CONTROL"

    picked = spoken_control(items, "Review", position="right", choices=exc.value.choices)
    assert picked["target"]["control"]["id"] == "c2"

    # Stale choice list (one button gone) must fail loudly
    with pytest.raises(ControlChoiceError) as stale:
        spoken_control([items[0]], "Review", position="right", choices=exc.value.choices)
    assert stale.value.code == "STALE_CONTROL_CHOICES"


def test_email_send_guard_and_replay_lock():
    assert email_request("send this email") is True
    assert email_request("send this email and delete everything") is False
    assert email_answer("yes send it") is True

    draft = _make_draft()
    assert verified_draft(draft) is True
    assert same_draft(draft, _make_draft()) is True
    assert verified_draft(_make_draft(subject="bad\u202esubject")) is False

    sent = SentDrafts()
    sent.claim(draft)
    assert sent.has(draft) is True
    with pytest.raises(ValueError):
        sent.claim(draft)


def test_input_guard_glide_and_double_tap():
    assert moved_during_action("standard", (10, 10), (15, 10)) is False
    assert moved_during_action("standard", (10, 10), (30, 10)) is True
    mw = MovementWatcher("standard")
    assert mw.check((100, 100), now=0.0) is False
    assert mw.check((120, 100), now=0.1) is True

    held = filter_idle_key_state(lambda vk: -1, lambda: 5000)
    assert held(0xB3) == 0  # media key ignored
    assert held(0x41) == 0  # stale non-modifier ignored when idle >= 2s

    pts = glide_points((0, 0), (100, 0))
    assert pts and pts[-1] == (100, 0)
    assert all(0 <= x <= 100 and y == 0 for x, y in pts)
    assert page_wheel(1.0, 1000) > 0

    dt = DoubleTap()
    assert dt.sample(pressed=True, count=1, modifiers=False, now_ms=1000) is False
    assert dt.sample(pressed=False, count=1, modifiers=False, now_ms=1100) is False
    assert dt.sample(pressed=True, count=2, modifiers=False, now_ms=1250) == "double"
