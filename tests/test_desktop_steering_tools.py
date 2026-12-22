"""Verify desktop steering tools (window focus, capture, click, keyboard) are registered and routed."""

from __future__ import annotations

from core.pi_runtime import PiAgentRuntime
from tools.arani_tools import build_registry


EXPECTED_STEERING_TOOLS = {
    "skydive_annotate_target",
    "screenshot_capture",
    "mouse_click",
    "keyboard_type",
    "keyboard_press",
    "keyboard_hotkey",
    "desktop_list_windows",
    "desktop_find_window",
    "desktop_focus_window",
    "desktop_get_active_window",
    "desktop_capture_active_window",
    "desktop_capture_window_by_title",
}


def test_desktop_steering_tools_registered():
    names = {t["name"] for t in build_registry().list_tools()}
    assert EXPECTED_STEERING_TOOLS.issubset(names)


def test_pi_runtime_selects_desktop_steering_tools_for_existing_tab_request():
    class _SpyCloudLLM:
        def __init__(self):
            self.seen_tools: list[str] = []
            self.seen_prompt = ""

        def is_large_model(self):
            return True

        def is_local_endpoint(self):
            return False

        def chat(self, messages, system_prompt="", tools=None, **kwargs):
            self.seen_tools = [t["name"] for t in (tools or [])]
            self.seen_prompt = system_prompt
            return {"content": "done", "tool_calls": []}

    spy = _SpyCloudLLM()
    rt = PiAgentRuntime(llm=spy, registry=build_registry())
    task = "i have already opened a tab with mysa trailer to play in brave, open that and turn on full screen and adjust the video settings to top quality"
    rt.run(task)

    assert {"desktop_focus_window", "desktop_find_window", "keyboard_hotkey", "keyboard_press", "mouse_click", "screenshot_capture"}.issubset(set(spy.seen_tools))
    assert "do NOT open a duplicate search URL" in spy.seen_prompt


def test_strip_binary_blobs_and_read_only_desktop_observation():
    huge = "data:image/png;base64," + ("A" * 20_000)
    cleaned = PiAgentRuntime._strip_binary_blobs(
        {"base64": huge, "dimensions": [1920, 1200], "origin": [0, 0], "monitor": 1}
    )
    assert cleaned["dimensions"] == [1920, 1200]
    assert cleaned["origin"] == [0, 0]
    assert cleaned["monitor"] == 1
    assert "omitted" in cleaned["base64"]
    assert len(str(cleaned)) < 200

    class _FakeReg:
        def execute(self, name, args):
            return {"ok": True, "tool": name}

    asked: list[str] = []

    def _approve(kind, payload):
        asked.append(payload["tool"])
        return False

    rt = PiAgentRuntime(llm=None, registry=_FakeReg(), approval_callback=_approve)
    assert rt.execute("desktop_find_window", {"title": "Brave"})["ok"] is True
    assert rt.execute("desktop_focus_window", {"title": "Brave"})["ok"] is True
    assert rt.execute("screenshot_capture", {"region": None})["ok"] is True
    assert rt.execute("keyboard_press", {"key": "playpause"})["ok"] is True
    assert asked == []

    try:
        rt.execute("mouse_click", {"x": 10, "y": 10})
    except PermissionError:
        pass
    assert asked == ["mouse_click"]


def test_skill_selector_picks_skydive_for_browser_media_tasks():
    from pathlib import Path
    from skills.loader import SkillLoader
    from skills.selector import SkillSelector

    lib = Path(__file__).resolve().parent.parent / "skills" / "library"
    names = [s.name for s in SkillSelector(SkillLoader(lib), top_k=2).select("pause the currently playing tab from brave")]
    assert "skydive-desktop-steer" in names


def test_browser_tab_inspect_registered_readonly_and_routed():
    from core.router import AraniRouter

    reg_names = {t["name"] for t in build_registry().list_tools()}
    assert {"inspect_browser_tabs", "switch_browser_tab"}.issubset(reg_names)

    router = AraniRouter()
    q = "see how many tabs and what each tab is about in brave browser, also tell me if something is playing"
    assert router.match_rules(q)["intent"] == "TASK"

    class _FakeReg:
        def execute(self, name, args):
            return {"ok": True, "tab_count": 2, "any_playing": True, "tabs": []}

    asked: list[str] = []
    rt = PiAgentRuntime(llm=None, registry=_FakeReg(), approval_callback=lambda k, p: (asked.append(p["tool"]), False)[1])
    res = rt.execute("inspect_browser_tabs", {"browser": "brave"})
    assert res["ok"] is True
    assert asked == []


def test_parse_tool_call_handles_prose_before_fenced_json_array():
    raw = (
        "To play a random tab from Brave, I'll use switch_browser_tab.\n\n"
        "```json\n"
        '[{"name": "switch_browser_tab", "parameters": {"query": "random", "browser": "brave", "playback": "play", "fullscreen": true}}]\n'
        "```"
    )
    parsed = PiAgentRuntime._parse_tool_call(raw)
    assert parsed == (
        "switch_browser_tab",
        {"query": "random", "browser": "brave", "playback": "play", "fullscreen": True},
    )



def test_router_sends_browser_and_media_control_to_task():
    from core.router import AraniRouter

    router = AraniRouter()
    assert router.match_rules("can you that playing movie on netflix in brave")["intent"] == "TASK"
    assert router.match_rules("pause the youtube video in chrome")["intent"] == "TASK"
    how_to = router.match_rules("how to make netflix fullscreen in brave")
    assert how_to is None or how_to["intent"] != "TASK"
    res = router.match_rules("recommend a good movie on netflix")
    assert res is None or res["intent"] != "TASK"


