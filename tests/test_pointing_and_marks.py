from core.marks import describe_marks, place_of, shape_of
from core.pointing import (
    fit_window,
    may_type,
    rematch,
    shot_fits,
    shot_map,
    shot_problem,
    snap_rect,
    to_screen,
    type_verdict,
)


def test_pointing_pixel_and_norm1000():
    m_px = shot_map((100, 200, 1000, 500), 1000, 500, scale="pixels")
    assert to_screen(m_px, 500, 250) == (600, 450)

    m_norm = shot_map((0, 0, 1920, 1080), 1280, 720, scale="norm1000")
    assert to_screen(m_norm, 500, 500) == (960, 540)

    assert shot_fits((0, 0, 1920, 1080), 1280, 720) is True
    assert shot_fits((0, 0, 1920, 1080), 800, 800) is False
    assert shot_problem(None, 1) is not None
    assert shot_problem({"turn": 1, "used": True}, 1) is not None
    assert shot_problem({"turn": 1, "used": False}, 2) is not None
    assert shot_problem({"turn": 2, "used": False}, 2) is None


def test_snap_fit_rematch_and_typing():
    assert snap_rect((10, 10, 50, 30), [(12, 11, 50, 30)]) == [12.0, 11.0, 50.0, 30.0]
    assert fit_window((10, 10, 800, 600), [(0, 0, 805, 605)]) == [0.0, 0.0, 805.0, 605.0]

    expected = {"role": "button", "label": "Save", "bounds": [10, 10, 60, 30]}
    fresh = [
        {"role": "button", "label": "Cancel", "bounds": [0, 0, 60, 30]},
        {"role": "button", "label": "Save", "bounds": [12, 10, 60, 30]},
    ]
    assert rematch(expected, fresh, 1)["label"] == "Save"
    assert may_type(True, "edit", False) is True
    assert may_type(False, "pane", True) is True
    assert may_type(False, "document", True) is False
    assert type_verdict("abc", "abcdef", "def") == "took"
    assert type_verdict("abc", "abc", "def") == "dropped"
    assert type_verdict("abc", "", "def") == "unconfirmed"


def test_marks_shapes_and_description():
    assert shape_of([(0, 0), (3, 4)]) == "dot"
    assert shape_of([(0, 0), (60, 0), (120, 2)]) == "underline"
    circle = [(50, 0), (100, 50), (50, 100), (0, 50), (50, 2)]
    assert shape_of(circle) == "circle"
    assert place_of((10, 10), (0, 0, 300, 300)) == "the top left"
    assert place_of((150, 150), (0, 0, 300, 300)) == "the middle"
    desc = describe_marks([circle], (0, 0, 300, 300))
    assert "circled" in desc
