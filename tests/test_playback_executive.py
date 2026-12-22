from types import SimpleNamespace

from agents.playback_executive import PlaybackPlan, verify
from core.frontdoor import handle_message
from tools import media_control as media


def test_contract_requires_every_requested_condition():
    plan = PlaybackPlan.parse("play episode 5 of One Piece on Crunchyroll", "brave", True)
    obs = dict(title="One Piece Episode 5 - Crunchyroll", browser="brave", profile="Personal",
               playing=True, positions=[12, 13], fullscreen=True, watch_page=True)
    assert all(verify(plan, obs).values())
    for key, wrong in [("title", "One Piece Episode 50"), ("title", "Other Episode 5"),
                       ("browser", "chrome"), ("playing", False),
                       ("positions", [12,12]), ("fullscreen", False), ("watch_page", False)]:
        assert not all(verify(plan, dict(obs, **{key: wrong})).values())


def test_cli_does_not_confirm_from_search_title(monkeypatch):
    monkeypatch.setattr("webbrowser.open", lambda url: True)
    hub = SimpleNamespace(config={"security": {"allow_network": True, "web_research_enabled": True}})
    result = handle_message("Play episode 5 of One Piece on Crunchyroll in Brave in fullscreen.",
                            "cli", "local", hub=hub, web_search_fn=lambda q,n: {"results": [
                                {"title": "One Piece Episode 5", "url": "https://www.crunchyroll.com/watch/ABC"}]})
    assert result["status"] == "needs_review"
    assert "profile" not in result["answer"] and "progress" in result["answer"]
    assert "fullscreen" in result["result"]["checks"]


def test_two_observations_same_window(monkeypatch):
    url = "https://www.crunchyroll.com/watch/ABC"
    plan = PlaybackPlan.parse("play One Piece S01E05", "brave", True)
    monkeypatch.setattr(media, "os", SimpleNamespace(name="nt"))
    window = SimpleNamespace(NativeWindowHandle=9)
    monkeypatch.setattr(media, "_player", lambda *_: (window, None, url))
    monkeypatch.setattr(media, "_buttons", lambda _: {"pause": None, "exit fullscreen": None})
    def observe(window, doc, plan, evidence):
        evidence.update(title="One Piece S1E5")
        points = evidence.setdefault("positions", [])
        points.append(len(points))
    monkeypatch.setattr(media, "_observe", observe)
    assert media.steer("brave", url, playback=True, fullscreen=True, plan=plan, timeout=2)["verified"]


def test_no_profile_gate_but_wrong_window_still_blocks(monkeypatch):
    plan = PlaybackPlan.parse("play One Piece episode 5", "brave", True)
    monkeypatch.setattr(media, "os", SimpleNamespace(name="nt"))
    calls = []
    monkeypatch.setattr(media, "_player", lambda *_: calls.append(1))
    result = media.steer("brave", "https://www.crunchyroll.com/watch/ABC", plan=plan, timeout=.1)
    assert calls and not result["verified"] and "profile" not in result["checks"]


def test_focus_change_before_verification(monkeypatch):
    plan = PlaybackPlan.parse("play One Piece episode 5", "brave", True)
    url = "https://www.crunchyroll.com/watch/ABC"
    monkeypatch.setattr(media, "os", SimpleNamespace(name="nt"))
    windows = iter([1, 2])
    monkeypatch.setattr(media, "_player", lambda *_: (SimpleNamespace(NativeWindowHandle=next(windows)), None, url))
    monkeypatch.setattr(media, "_buttons", lambda _: {"pause": None, "exit fullscreen": None})
    monkeypatch.setattr(media, "_observe", lambda w,d,p,e: e.update(
        title="One Piece E5", positions=[1,2]))
    result = media.steer("brave", url, plan=plan, playback=True, fullscreen=True)
    assert not result["verified"] and not result["checks"]["watch_page"]


def test_malformed_playback_samples_are_not_progress():
    plan = PlaybackPlan.parse("play One Piece on Crunchyroll", "brave", False)
    for samples in [None, ["1", "2"], [1, 5, 3], [1, float("inf")], [False, True]]:
        assert not verify(plan, {"positions": samples})["progress"]
