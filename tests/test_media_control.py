import sys
from types import SimpleNamespace
from unittest.mock import Mock

from core.frontdoor import handle_message
from tools import media_control as media, web_intelligence as web
from tools.advanced_desktop_tools import WindowManager


def test_skydive_fullscreen_and_browser(monkeypatch):
    hub = SimpleNamespace(config={"security": {"allow_network": True, "web_research_enabled": True}})
    def ask(text):
        return handle_message(text, "cli", "local", hub=hub)

    assert ask("enable skydive mode")["status"] == "completed"
    assert hub.skydive_enabled
    open_video = Mock(return_value={"title": "Music", "url": "https://www.youtube.com/watch?v=abcdefghijk",
                      "success": True, "browser": "brave", "playing": True, "fullscreen": True})
    monkeypatch.setattr(web, "open_url_in_browser", open_video)
    assert ask("open YouTube in Brave and play something in full screen mode")["status"] == "completed"
    assert open_video.call_args.args == ("open YouTube and play something",)
    assert open_video.call_args.kwargs["browser"] == "brave"
    assert open_video.call_args.kwargs["fullscreen"]
    ask("play jazz on YouTube")
    assert open_video.call_args.kwargs["browser"] == "default"
    ask("disable skydive mode")
    assert not hub.skydive_enabled


def test_episode_resolution_and_ambiguity():
    opened = []
    rows = [{"title": "Example Show Season 2 Episode 4", "snippet": "Episode 3",
             "url": "https://www.crunchyroll.com/watch/WRONG"},
            {"title": "Example Show Season 2 Episode 3", "url": "https://evil.example/watch/WRONG"},
            {"title": "Example Show S02E03", "url": "https://www.crunchyroll.com/watch/RIGHT"}]
    def run():
        return web.open_url_in_browser("play episode 3 of Example Show season 2 on Crunchyroll using my browser",
                                      search_fn=lambda q, n: {"results": rows}, open_fn=opened.append)
    assert run()["url"].endswith("/RIGHT")
    rows.append(dict(rows[-1], url="https://www.crunchyroll.com/watch/OTHER"))
    assert run()["search_only"]
    assert opened[-1].startswith("https://www.crunchyroll.com/search?")


def test_native_playback_and_fullscreen(monkeypatch):
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    monkeypatch.setattr(web.WebIntelligence, "inspect_url_safety", lambda self, u: {"safe": True})
    monkeypatch.setattr(web, "_browser_executable", lambda b: "brave.exe")
    launch = Mock(return_value="brave")
    monkeypatch.setattr(web, "_open_with_browser", launch)
    monkeypatch.setattr(media, "os", SimpleNamespace(name="nt"))
    window = SimpleNamespace(NativeWindowHandle=1)
    monkeypatch.setattr(media, "_player", lambda b, e: (window, None, url))
    play, full = Mock(), Mock()
    states = iter([{"play": play}, {"pause": None, "fullscreen": full},
                   {"pause": None, "exit fullscreen": None}])
    monkeypatch.setattr(media, "_buttons", lambda d: next(states))
    result = web.open_url_in_browser(url, browser="brave", fullscreen=True)
    assert result["verified"] and result["playing"] and result["fullscreen"]
    play.GetInvokePattern.return_value.Invoke.assert_called_once()
    full.GetInvokePattern.return_value.Invoke.assert_called_once()
    launch.assert_called_once()


def test_followup_and_window_ambiguity(monkeypatch):
    w = Mock(title="Sample - YouTube - Brave", isMinimized=True, isActive=True)
    windows = [w]
    monkeypatch.setitem(sys.modules, "pygetwindow", SimpleNamespace(
        getAllWindows=lambda: windows, getWindowsWithTitle=lambda title: windows))
    act = Mock(return_value={"verified": True})
    monkeypatch.setattr(media, "steer", act)
    assert media.current_command("make it fullscreen")["status"] == "completed"
    assert act.call_args.kwargs["fullscreen"]
    w.restore.assert_called_once()
    windows.append(w)
    assert media.current_command("pause the video in Brave")["status"] == "needs_review"
    act.assert_called_once()
    manager = WindowManager()
    manager.backend = "pygetwindow"
    assert not manager.focus_window("Brave")["success"]
    assert not manager.minimize_window("Brave")["success"]
    w.minimize.assert_not_called()


def test_site_navigation_and_followup(monkeypatch):
    hub = SimpleNamespace(config={"security": {"allow_network": True, "web_research_enabled": True}})
    opened = Mock(return_value=dict(success=True, url="https://example.com", title="Example", browser="vivaldi"))
    monkeypatch.setattr(web, "open_url_in_browser", opened)
    handle_message("visit example.com in Vivaldi", "cli", "local", hub=hub)
    assert opened.call_args.args == ("https://example.com",)
    assert opened.call_args.kwargs["browser"] == "vivaldi"
    task = "open https://example.com in Edge and click More"
    handler = Mock(return_value={"status": "needs_review", "answer": "Checking"})
    handle_message(task, "cli", "local", hub=hub, task_handler=handler)
    assert handler.call_args.kwargs["text"] == task
    assert opened.call_count == 1


def test_browser_actions_require_unique_target_and_new_evidence(monkeypatch):
    url = "https://example.com/"
    button = Mock(IsOffscreen=False, IsPassword=False, IsEnabled=True,
                  ControlTypeName="ButtonControl", Name="Expand")
    controls = [button, button]
    monkeypatch.setattr(web.WebIntelligence, "inspect_url_safety", lambda self, url: {"safe": True})
    monkeypatch.setattr(media, "_active_page", lambda browser: (SimpleNamespace(NativeWindowHandle=1), Mock(), url))
    monkeypatch.setitem(sys.modules, "uiautomation", SimpleNamespace(
        WalkControl=lambda doc, **kw: [(c, 1) for c in controls]))
    invoke = button.GetInvokePattern.return_value.Invoke
    assert not media.browser_page(url, "edge", "click", "Expand", expected="Details")["verified"]
    invoke.assert_not_called()
    controls.pop()
    invoke.side_effect = lambda: controls.append(Mock(IsOffscreen=False, IsPassword=False, Name="Details"))
    assert media.browser_page(url, "edge", "click", "Expand", expected="Details")["verified"]
    invoke.assert_called_once()
    assert not media.browser_page(url, "edge", "click", "Expand", expected="Details")["verified"]
    invoke.assert_called_once()


def test_destination_click_checks_final_title_without_replaying(monkeypatch):
    origin = "https://example.org/"
    target = origin + "guide"
    link = Mock(IsOffscreen=False, IsPassword=False, IsEnabled=True, Name="Guide", ControlTypeName="HyperlinkControl")
    page = [SimpleNamespace(NativeWindowHandle=42), SimpleNamespace(Name="Home"), origin]
    monkeypatch.setattr(web.WebIntelligence, "inspect_url_safety", lambda self, url: {"safe": True})
    monkeypatch.setattr(media, "_active_page", lambda browser: page)
    monkeypatch.setitem(sys.modules, "uiautomation", SimpleNamespace(WalkControl=lambda *a, **k: [(link, 1)]))
    invoke = link.GetInvokePattern.return_value.Invoke
    def navigate():
        page[1].Name = "Guide"
        page[2] = target
    invoke.side_effect = navigate
    assert media.browser_page(origin, "edge", "click", "Guide", expected="Guide", destination=target)["verified"]
    invoke.assert_called_once()
