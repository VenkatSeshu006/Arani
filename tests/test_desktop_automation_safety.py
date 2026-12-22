import threading

from types import SimpleNamespace

from agents.vision_agent import VisionAgent
from tools.desktop_tools import VisionLoop, desktop_control_lease


def _loop(capture_results, mouse_click=None):
    loop = VisionLoop.__new__(VisionLoop)
    loop.capture = SimpleNamespace(capture=lambda: next(capture_results))
    loop.mouse = SimpleNamespace(click=mouse_click or (lambda x, y: {"success": True}))
    loop.keyboard = SimpleNamespace(
        type_text=lambda text: {"success": True, "text": text},
        press=lambda key: {"success": True, "key": key},
    )
    loop.llm = None
    loop.history = []
    return loop


def _screenshot():
    return {"success": True, "base64": "data:image/png;base64,abc", "dimensions": (100, 80)}


def test_vision_loop_requires_action_planner_before_capturing():
    captures = []
    loop = _loop(iter(()), lambda: captures.append(True))

    result = loop.execute_sequence("Open the settings window")

    assert result["success"] is False
    assert result["verified"] is False
    assert result["status"] == "needs_review"
    assert captures == []


def test_vision_loop_reports_success_only_after_verification():
    captures = iter([_screenshot(), _screenshot()])
    actions = []
    loop = _loop(
        captures,
        lambda x, y: actions.append((x, y)) or {"success": True},
    )

    result = loop.execute_sequence(
        "Click 'Settings'",
        max_iterations=2,
        verify_callback=lambda screen: len(actions) == 1,
        action_callback=lambda task, screen, history: {"action": "click", "x": 20, "y": 30},
    )

    assert result["success"] is True
    assert result["verified"] is True
    assert result["status"] == "completed"
    assert result["steps"][-1]["action"] == "verify"


def test_vision_loop_rejects_out_of_bounds_click():
    clicked = []
    loop = _loop(iter([_screenshot()]), lambda x, y: clicked.append((x, y)) or {"success": True})

    result = loop.execute_sequence(
        "Click the requested button",
        action_callback=lambda task, screen, history: {"action": "click", "x": 100, "y": 10},
    )

    assert result["success"] is False
    assert result["status"] == "needs_review"
    assert "outside" in result["error"]
    assert clicked == []


def test_vision_loop_maps_relative_coordinates_to_non_primary_monitor():
    screenshot = {**_screenshot(), "origin": (-100, 25)}
    clicked = []
    loop = _loop(iter([screenshot, screenshot]), lambda x, y: clicked.append((x, y)) or {"success": True})

    result = loop.execute_sequence(
        'Click "Settings"',
        max_iterations=1,
        verify_callback=lambda screen: bool(clicked),
        action_callback=lambda task, screen, history: {"action": "click", "x": 20, "y": 30},
    )

    assert result["success"] is True
    assert clicked == [(-80, 55)]


def test_vision_loop_never_treats_exhaustion_as_completion():
    loop = _loop(iter([_screenshot(), _screenshot()]))

    result = loop.execute_sequence(
        "Navigate to settings",
        max_iterations=1,
        verify_callback=lambda screen: False,
        action_callback=lambda task, screen, history: {"action": "press", "key": "tab"},
    )

    assert result["success"] is False
    assert result["verified"] is False
    assert result["status"] == "needs_review"
    assert "budget exhausted" in result["error"]


def test_desktop_control_lease_rejects_concurrent_ownership():
    entered = threading.Event()
    release = threading.Event()

    def hold_lease():
        with desktop_control_lease(timeout_seconds=1):
            entered.set()
            release.wait(timeout=1)

    worker = threading.Thread(target=hold_lease)
    worker.start()
    assert entered.wait(timeout=1)
    try:
        try:
            with desktop_control_lease(timeout_seconds=0.01):
                raise AssertionError("A second task acquired the active desktop lease.")
        except TimeoutError:
            pass
    finally:
        release.set()
        worker.join(timeout=1)

    assert not worker.is_alive()


def test_ocr_target_match_supports_multiword_labels_and_rejects_ambiguity():
    blocks = [
        {"text": "Open", "confidence": 95, "bbox": {"x": 10, "y": 10, "width": 20, "height": 10}},
        {"text": "file", "confidence": 0.95, "bbox": {"x": 32, "y": 10, "width": 15, "height": 10}},
    ]

    bounds = VisionAgent._find_text_bounds(blocks, "Open file")
    assert bounds == {"x": 10, "y": 10, "width": 37, "height": 10}
    assert VisionAgent._find_text_bounds(blocks * 2, "Open file") is None


def test_action_planner_rejects_unquoted_model_click_target():
    agent = VisionAgent.__new__(VisionAgent)
    agent.llm = SimpleNamespace(generate=lambda **kwargs: '{"action":"click_text","target":"Delete"}')
    agent.vision_loop = SimpleNamespace(llm=agent.llm)
    agent.ocr = SimpleNamespace(
        extract_text=lambda image: {
            "success": True,
            "text": "Delete",
            "blocks": [{
                "text": "Delete",
                "confidence": 0.99,
                "bbox": {"x": 1, "y": 2, "width": 30, "height": 10},
            }],
        }
    )

    result = agent._plan_next_action(
        "Click the delete control",
        _screenshot(),
        [],
        approved_risks=set(),
    )

    assert "not explicitly quoted" in result["error"]


def test_action_planner_requires_approval_for_destructive_target():
    agent = VisionAgent.__new__(VisionAgent)
    agent.llm = SimpleNamespace(generate=lambda **kwargs: '{"action":"click_text","target":"Delete"}')
    agent.vision_loop = SimpleNamespace(llm=agent.llm)
    agent.ocr = SimpleNamespace(
        extract_text=lambda image: {
            "success": True,
            "text": "Delete",
            "blocks": [{
                "text": "Delete",
                "confidence": 0.99,
                "bbox": {"x": 1, "y": 2, "width": 30, "height": 10},
            }],
        }
    )

    result = agent._plan_next_action(
        'Delete the record by clicking "Delete"',
        _screenshot(),
        [],
        approved_risks=set(),
    )

    assert "requires supervisor approval" in result["error"]


def test_type_result_does_not_echo_entered_text():
    agent = VisionAgent.__new__(VisionAgent)
    agent.vision_loop = _loop(iter(()))

    result = agent._handle_type({"text": "private value"}, {"_authorization_request": 'Type "private value"'})

    assert result["success"] is True
    assert "private value" not in result["result"]
    assert result["details"] == {"success": True}
