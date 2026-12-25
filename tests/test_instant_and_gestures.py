from core.action_clock import ActionTiming, SessionClock
from core.element_table import ElementTable
from tools.gesture_lane import Gesture, Lane, Rect, classify
from tools.instant_commands import match_instant


def test_instant_commands_and_repeat_window():
    assert match_instant("open Notepad").kind == "open"
    assert match_instant("open settings and turn on dark mode") is None
    assert match_instant("scroll down 2").dy == 240
    assert match_instant("scroll up half a page").pages == -0.5
    assert match_instant("next tab").keys == ("control", "tab")
    assert match_instant("zoom in").keys == ("control", "=")
    assert match_instant("right click").button == "right"

    rep = match_instant("a little more", last_scroll=(10.0, 0, 240), now=15.0)
    assert rep is not None and rep.kind == "repeat" and rep.scale == 0.5
    assert match_instant("again", last_scroll=(10.0, 0, 240), now=40.0) is None


def test_gesture_lane_hold_to_drag():
    lane = Lane(Rect(0, 0, 1000, 1000))
    assert lane.lines(Gesture("hold", 0.1, 0.1)) == []
    assert lane.held is True
    assert lane.lines(Gesture("release", 0.5, 0.5)) == ["drag 100 100 500 500"]
    assert lane.held is False

    g = classify([(0.2, 0.2, 0.0, 0.0, -2.0)], held=False)
    assert g.kind == "scroll" and g.ticks == -2


def test_element_table_and_action_clock():
    tbl = ElementTable(
        "t1",
        frame_seq=1,
        width=1000,
        height=500,
        elements={
            1: {"role": "AXButton", "title": "Search", "x": 100, "y": 50, "w": 80, "h": 40},
            2: {"role": "AXButton", "title": "Offscreen", "x": 2000, "y": 50, "w": 80, "h": 40},
        },
    )
    lines = tbl.lines(space="norm1000")
    assert len(lines) == 1
    assert '#1 button "Search" @140,140' in lines[0]

    clk = SessionClock()
    timing = ActionTiming(turn=1, index=0, command="click 10 20", frame_t=0.0, request_t=0.05, dispatched_t=0.25)
    assert timing.clocks()["observation"] == 50.0
    assert timing.clocks()["total"] == 250.0
    assert clk.now() >= 0.0
