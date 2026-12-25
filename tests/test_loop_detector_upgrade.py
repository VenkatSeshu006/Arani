from core.loop_detector import LoopDetector, scrub_error_text


def test_unchanged_results_block_but_changed_results_reset():
    det = LoopDetector(repeat_limit=3)
    det.record("mouse_click", {"x": 10, "y": 10}, result="screen:same")
    det.record("mouse_click", {"x": 10, "y": 10}, result="screen:same")
    assert det.should_block("mouse_click", {"x": 10, "y": 10}) is False
    det.record("mouse_click", {"x": 10, "y": 10}, result="screen:same")
    assert det.should_block("mouse_click", {"x": 10, "y": 10}) is True

    det.record("mouse_click", {"x": 10, "y": 10}, result="screen:changed")
    assert det.should_block("mouse_click", {"x": 10, "y": 10}) is False


def test_look_action_never_blocked_and_goal_limits():
    det = LoopDetector(repeat_limit=2, goal_limit=2, fail_limit=3, ran_nothing_free=2)
    for _ in range(5):
        det.record("screenshot_capture", {}, result="same")
    assert det.should_block("screenshot_capture", {}) is False

    # Stale checks get free allowance first
    det.record_goal_outcome("click:save", ok=False, ran_nothing=True)
    det.record_goal_outcome("click:save", ok=False, ran_nothing=True)
    assert det.is_goal_stuck("click:save") is False

    det.record_goal_outcome("click:save", ok=False)
    det.record_goal_outcome("click:save", ok=False)
    assert det.is_goal_stuck("click:save") is True


def test_scrub_error_text():
    raw = 'Failed clicking "Secret Button" at https://example.com alice@example.com C:\\Users\\Bob\\a.txt'
    cleaned = scrub_error_text(raw)
    assert "Secret Button" not in cleaned
    assert "[url]" in cleaned
    assert "[email]" in cleaned
    assert "[path]" in cleaned
