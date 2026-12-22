"""Local player steering through Windows accessibility, scoped to a verified tab."""
import os
import re
import time
from urllib.parse import urlsplit

FULL = re.compile(r"\b(?:(?:and\s+)?(?:make (?:it |the video )?|put it |switch to ))?(?:(?:in|on|to) )?(?:the )?full[- ]?screen(?: mode)?\b", re.I)
MY_BROWSER = re.compile(r"\b(?:using|on|in|via|with) (?:my|the) (?:logged[- ]in |signed[- ]in |current )?browser\b", re.I)
_PROGRAMS = {"brave": "brave.exe", "chrome": "chrome.exe", "edge": "msedge.exe", "firefox": "firefox.exe", "opera": "opera.exe", "vivaldi": "vivaldi.exe", "browseros": "browseros.exe"}


def media_id(url):
    from tools.web_intelligence import _youtube_id
    parts = urlsplit(url)
    if parts.scheme != "https" or "@" in parts.netloc or ":" in parts.netloc:
        return None
    if video := _youtube_id(url):
        return "youtube", video
    if parts.netloc.lower() in {"www.crunchyroll.com", "crunchyroll.com"}:
        match = re.match(r"^/(?:[a-z]{2}(?:-[a-z]{2})?/)?watch/([A-Za-z0-9]+)(?:/|$)", parts.path, re.I)
        if match:
            return "crunchyroll", match[1]
    return None


def _active_page(browser, *, window=None):
    import uiautomation as ui
    if window is None:
        window = ui.GetForegroundControl()
    exe = next((p.exeName.lower() for p in ui.GetProcesses(False) if p.pid == window.ProcessId), "")
    if exe not in _PROGRAMS.values() or (browser in _PROGRAMS and exe != _PROGRAMS[browser]):
        return None
    from uiautomation import uiautomation as native
    api = native._AutomationClient.instance().IUIAutomation
    docs = window.Element.FindAll(4, api.CreatePropertyCondition(30003, ui.ControlType.DocumentControl))
    for index in range(min(docs.Length, 25)):
        element = docs.GetElement(index)
        if element.CurrentIsOffscreen:
            continue
        url = element.GetCurrentPropertyValue(30045)
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            return window, ui.Control.CreateControlFromElement(element), url
    return None


def _player(browser, expected):
    page = _active_page(browser)
    if not page:
        return None
    window, doc, url = page
    if not media_id(url) or (expected and media_id(url) != expected):
        return None
    return window, doc, url


def browser_page(url: str, browser: str = "default", action: str = "inspect",
                 label: str = "", value: str = "", expected: str = "", destination: str = ""):
    """Operate only on an exact foreground web document. Never send global keys."""
    def failed(reason):
        return {"status": "needs_review", "verified": False, "error": reason}

    from tools.web_intelligence import WebIntelligence
    browser = browser.lower()
    if browser not in (*_PROGRAMS, "default") or action not in {"inspect", "click", "fill", "verify"}:
        return failed("Unsupported browser or operation")
    if not WebIntelligence().inspect_url_safety(url).get("safe"):
        return failed("Expected a public web URL")
    if destination and (action != "click" or not WebIntelligence().inspect_url_safety(destination).get("safe")):
        return failed("Destination requires a click and an exact public URL")
    if action == "verify" and not expected.strip():
        return failed("Specify the visible text to verify")
    try:
        import uiautomation as ui
        def current(target=url):
            page = _active_page(browser)
            # A read-only label assertion can target an explicitly named browser
            # without stealing focus. Never inspect or mutate background tabs.
            if action == "verify" and browser != "default" and (not page or page[2] != url):
                page = next((match for w in ui.GetRootControl().GetChildren()
                             if (match := _active_page(browser, window=w)) and match[2] == url), None)
            if not page or page[2] != target:
                raise ValueError("Page changed")
            return page[0].NativeWindowHandle, page[1]

        handle, doc = current()
        def visible(doc):
            for i, (c, _) in enumerate(ui.WalkControl(doc, maxDepth=25)):
                if i >= 500:
                    break
                if not c.IsOffscreen and not c.IsPassword and c.Name:
                    yield c

        if action == "inspect":
            controls = [{"type": c.ControlTypeName, "label": c.Name[:120]}
                        for c in visible(doc) if c.ControlTypeName in
                        {"ButtonControl", "HyperlinkControl", "EditControl", "CheckBoxControl", "TextControl"}]
            if current()[0] != handle:
                return failed("Window changed")
            return {"ok": True, "content_is_untrusted": True, "controls": controls[:60], "url": url}
        if action != "verify":
            kinds = {"EditControl"} if action == "fill" else {"ButtonControl", "HyperlinkControl", "CheckBoxControl"}
            matches = [c for c in visible(doc) if c.ControlTypeName in kinds and c.Name == label and c.IsEnabled]
            if len(matches) != 1 or current()[0] != handle:
                return failed("Target missing, ambiguous or no longer focused")
            item = matches[0]
            if action == "fill":
                pattern = item.GetValuePattern()
                pattern.SetValue(value)
                if current()[0] == handle and pattern.Value == value:
                    return {"ok": True, "verified": True}
                return failed("Field contents unverified")
            if not expected.strip() or (destination in ("", url) and any(c.Name == expected for c in visible(doc))):
                return failed("Specify a new visible label as the click outcome")
            if current()[0] != handle:
                return failed("Window changed")
            item.GetInvokePattern().Invoke()
        target = destination or url
        for _ in range(15 if destination else 5):
            if destination:
                page = _active_page(browser)
                if not page or page[0].NativeWindowHandle != handle:
                    break
                if page[2] == url and target != url:
                    time.sleep(.3)
                    continue
            active, doc = current(target)
            if active != handle:
                break
            title_matches = (action == "verify" or target != url) and doc.Name == expected
            if (title_matches or any(c.Name == expected for c in visible(doc))) and current(target)[0] == handle:
                return {"ok": True, "verified": True, "url": target}
            time.sleep(.3)
        return failed("Expected page state not observed")
    except Exception:
        return failed("Cannot verify the foreground browser, URL or accessible controls. Check the page before retrying.")


def _buttons(doc):
    from uiautomation import uiautomation as ui
    # Use one native tree query instead of traversing every comment and recommendation.
    api = ui._AutomationClient.instance().IUIAutomation
    condition = api.CreatePropertyCondition(30003, ui.ControlType.ButtonControl)
    items = doc.Element.FindAll(4, condition)
    controls = {}
    for index in range(min(items.Length, 150)):
        item = items.GetElement(index)
        name = re.sub(r"\s*\([kf]\)$", "", item.CurrentName.strip().lower())
        name = name.replace("full screen", "fullscreen")
        if name in {"play", "pause", "fullscreen", "exit fullscreen", "enter fullscreen"} and item.CurrentIsEnabled:
            controls.setdefault(name, ui.Control.CreateControlFromElement(item))
    return controls


def _observe(window, doc, plan, evidence):
    evidence["title"] = doc.Name
    slider = doc.SliderControl(searchDepth=30, RegexName=r"(?i)^(?:seek|progress|video progress|timeline|playback position)(?: bar)?$")
    if slider.Exists(0, 0):
        value = float(slider.GetRangeValuePattern().Value)
        points = evidence.setdefault("positions", [])
        if points and value < points[-1]:
            points.clear()
        points.append(value)
        del points[:-3]
    else:
        evidence.pop("positions", None)


def steer(browser=None, url=None, *, playback=None, fullscreen=None, timeout=12, service=None, plan=None):
    """Never send global keys. Check the foreground document again before each invocation."""
    expected = media_id(url) if url else None
    state = {"playing": None, "fullscreen": None, "verified": False}
    if os.name != "nt" or (url and not expected):
        return state
    deadline = time.monotonic() + timeout
    sent = set()
    evidence = {}
    handle = None
    if plan:
        from agents.playback_executive import verify
        state["checks"] = verify(plan, evidence)
    while time.monotonic() < deadline:
        try:
            current = _player(browser, expected)
            if current:
                window, doc, current_url = current
                expected = media_id(current_url)
                if service and service != expected[0]:
                    return state
                if plan:
                    if handle is not None and handle != window.NativeWindowHandle:
                        break
                    handle = window.NativeWindowHandle
                    evidence.update(browser=browser, watch_page=True)
                    _observe(window, doc, plan, evidence)
                controls = _buttons(doc)
                state.update(playing=None, fullscreen=None)
                if ("pause" in controls) != ("play" in controls):
                    state["playing"] = "pause" in controls
                if bool(controls.keys() & {"fullscreen", "enter fullscreen"}) != ("exit fullscreen" in controls):
                    state["fullscreen"] = "exit fullscreen" in controls
                if plan:
                    if state["playing"] is not True:
                        evidence.pop("positions", None)
                    evidence.update(playing=state["playing"], fullscreen=state["fullscreen"])
                    state["checks"] = verify(plan, evidence)
                    if not all(ok for key, ok in state["checks"].items()
                               if key not in {"playing", "progress", "fullscreen"}):
                        evidence.pop("positions", None)
                        time.sleep(.35)
                        continue
                action = None
                if playback is not None and state["playing"] != playback:
                    action = "play" if playback else "pause"
                elif fullscreen is not None and state["fullscreen"] != fullscreen:
                    action = ("enter fullscreen" if "enter fullscreen" in controls else "fullscreen") if fullscreen else "exit fullscreen"
                else:
                    if not plan:
                        return {**state, "verified": True}
                    if all(state["checks"].values()):
                        final = _player(browser, expected)
                        if final and final[0].NativeWindowHandle == handle:
                            return {**state, "verified": True}
                        state["checks"]["watch_page"] = False
                        break
                if action in controls and action not in sent:
                    check = _player(browser, expected)
                    if check and check[0].NativeWindowHandle == window.NativeWindowHandle:
                        controls[action].GetInvokePattern().Invoke()
                        sent.add(action)
            elif sent:
                break
        except ImportError:
            break
        except Exception:
            # A navigation can briefly invalidate every accessibility element.
            pass
        time.sleep(.35)
    return state


def crunchyroll(text, search_fn=None):
    from tools.web_intelligence import WebIntelligence
    direct = re.search(r"https://\S+", text)
    if direct:
        url = direct[0].rstrip(".,!?")
        if (media_id(url) or (None,))[0] != "crunchyroll":
            raise ValueError("Use a Crunchyroll episode link.")
        return url, "Crunchyroll episode"
    query = re.sub(r"\b(?:(?:on|in|using|from|via) )?crunchyroll\b", "", text, flags=re.I)
    query = re.sub(r"^(?:(?:please|can you|could you|would you|open|and|watch|play|stream)\s+)+", "", query.strip()+" ", flags=re.I)
    query = " ".join(query.split()).strip(" .,!?")
    episode = re.search(r"(?:\b(?:episode|ep\.?)\s*#?|e)(\d+)\b", query, re.I)
    season = re.search(r"\b(?:season\s*|s)(\d+)", query, re.I)
    if not episode:
        return None, query
    show = re.sub(r"\b(?:season\s*|s)\d+|(?:\b(?:episode|ep\.?)\s*#?|e)\d+\b|\b(?:of|the|from|for|me)\b", " ", query, flags=re.I)
    words = set(re.findall(r"\w+", show.casefold()))
    if not words:
        raise ValueError("Please specify the series and episode number.")
    search = search_fn or WebIntelligence().web_search
    matches = {}
    try:
        results = search(f"site:crunchyroll.com/watch/ {query}", 8).get("results") or []
    except Exception:
        return None, query
    for item in results:
        url = item.get("url") or ""
        if not isinstance(url, str) or not re.match(r"^https://(?:www\.)?crunchyroll\.com/", url, re.I):
            continue
        identity = media_id(url)
        if not identity or identity[0] != "crunchyroll":
            continue
        title = item.get("title") or ""
        evidence = title + " " + (item.get("snippet") or "")[:160]
        if not words <= set(re.findall(r"\w+", title.casefold())):
            continue
        ep = re.search(r"(?:\b(?:episode|ep\.?)\s*#?|\be|(?<=\d)e)(\d+)\b", evidence, re.I)
        sn = re.search(r"\b(?:season\s*|s)(\d+)(?:\b|e\d)", evidence, re.I)
        if not ep or int(ep[1]) != int(episode[1]):
            continue
        if season and (not sn or int(sn[1]) != int(season[1])):
            continue
        matches[identity] = (url, title)
    return next(iter(matches.values())) if len(matches) == 1 else (None, query)


def current_command(text, skydive=False):
    from tools.web_intelligence import BROWSER_CLAUSE
    named = BROWSER_CLAUSE.search(text)
    browser = named[1].lower() if named else "default"
    command = " ".join(MY_BROWSER.sub("", BROWSER_CLAUSE.sub("", text)).lower().split()).strip(" .!?")
    command = re.sub(r"^(?:(?:please|can you|could you|would you) )+", "", command)
    match = re.fullmatch(
        r"(pause|resume|play|exit full[- ]?screen|full[- ]?screen|make|put|switch)"
        r"(?: (?:on |the |my |current |active )*(youtube|crunchyroll))?"
        r"(?: (?:the |my |current |active )*(video|episode|player|it|tab))?"
        r"(?: (?:in |to )?full[- ]?screen(?: mode)?)?", command)
    if not match:
        return None
    verb, service, item = match.groups()
    playback = fullscreen = None
    if verb == "play" and not FULL.search(command) and not skydive:
        return None
    if verb in {"pause", "resume", "play"}:
        if not (service or item or named or skydive):
            return None
        playback = verb != "pause"
    if FULL.search(command):
        fullscreen = not verb.startswith("exit")
    elif playback is None:
        return None
    result = {}
    try:
        import pygetwindow
        windows = [w for w in pygetwindow.getAllWindows()
                   if re.search(service or r"youtube|crunchyroll", w.title, re.I)
                   and (browser == "default" or browser in w.title.lower())]
        if len(windows) == 1:
            window = windows[0]
            if window.isMinimized:
                window.restore()
            window.activate()
            if window.isActive:
                result = steer(browser, playback=playback, fullscreen=fullscreen, service=service, timeout=4)
    except Exception as exc:
        result = {"error": str(exc)}
    ok = result.get("verified")
    return {"intent": "TASK", "status": "completed" if ok else "needs_review", "result": result,
            "answer": f"Verified {command}." if ok else
                      "I couldn't verify the player. Keep one matching browser window open with the video tab selected."}


def inspect_browser_tabs(browser: str = "brave") -> dict:
    """Read-only inspection of open tabs and audio-playing status in a Windows browser via UI Automation."""
    key = str(browser or "brave").strip().lower()
    if key not in (*_PROGRAMS, "default"):
        return {"ok": False, "error": f"Unsupported browser: {browser}"}
    target_exes = set(_PROGRAMS.values()) if key == "default" else {_PROGRAMS[key]}
    try:
        import uiautomation as ui
        from uiautomation import uiautomation as native

        exe_by_pid = {p.pid: p.exeName.lower() for p in ui.GetProcesses(False)}
        api = native._AutomationClient.instance().IUIAutomation
        tab_cond = api.CreatePropertyCondition(30003, ui.ControlType.TabItemControl)
        tabs: list[dict] = []
        windows_found = 0
        for win in ui.GetRootControl().GetChildren():
            exe = exe_by_pid.get(win.ProcessId, "")
            if exe not in target_exes:
                continue
            win_title = (win.Name or "").strip()
            if not win_title:
                continue
            windows_found += 1
            items = win.Element.FindAll(4, tab_cond)
            for idx in range(min(items.Length, 100)):
                el = items.GetElement(idx)
                if el.CurrentIsOffscreen:
                    continue
                name = (el.CurrentName or "").strip()
                if not name:
                    continue
                low = name.lower()
                playing = any(tok in low for tok in ("audio playing", "is playing audio", "playing audio"))
                selected = False
                try:
                    selected = bool(ui.Control.CreateControlFromElement(el).GetSelectionItemPattern().IsSelected)
                except Exception:
                    pass
                tabs.append({
                    "window": win_title[:120],
                    "title": name[:180],
                    "active": selected,
                    "playing": playing,
                })
        return {
            "ok": True,
            "browser": key,
            "windows": windows_found,
            "tab_count": len(tabs),
            "any_playing": any(t["playing"] for t in tabs),
            "tabs": tabs,
            "content_is_untrusted": True,
        }
    except Exception as exc:
        return {"ok": False, "browser": key, "error": f"Could not inspect {key} tabs: {exc}"}


def switch_browser_tab(
    query: str,
    browser: str = "brave",
    playback: str | None = None,
    fullscreen: bool = False,
) -> dict:
    """Switch to an open browser tab matching query tokens via UI Automation, optionally controlling playback/fullscreen."""
    key = str(browser or "brave").strip().lower()
    if key not in (*_PROGRAMS, "default"):
        return {"ok": False, "error": f"Unsupported browser: {browser}"}
    tokens = [t for t in re.findall(r"[a-z0-9]+", str(query or "").lower()) if len(t) >= 2]
    if not tokens:
        return {"ok": False, "error": "Provide tab title keywords in query."}
    target_exes = set(_PROGRAMS.values()) if key == "default" else {_PROGRAMS[key]}
    try:
        import uiautomation as ui
        from uiautomation import uiautomation as native

        exe_by_pid = {p.pid: p.exeName.lower() for p in ui.GetProcesses(False)}
        api = native._AutomationClient.instance().IUIAutomation
        tab_cond = api.CreatePropertyCondition(30003, ui.ControlType.TabItemControl)

        candidates: list[tuple[int, object, object, str]] = []
        all_tabs: list[tuple[object, object, str]] = []
        all_titles: list[str] = []
        pick_random = str(query or "").strip().lower() in {"random", "any", "*"}
        for win in ui.GetRootControl().GetChildren():
            if exe_by_pid.get(win.ProcessId, "") not in target_exes:
                continue
            if not (win.Name or "").strip():
                continue
            items = win.Element.FindAll(4, tab_cond)
            for idx in range(min(items.Length, 100)):
                el = items.GetElement(idx)
                if el.CurrentIsOffscreen:
                    continue
                name = (el.CurrentName or "").strip()
                if not name:
                    continue
                all_titles.append(name[:120])
                all_tabs.append((win, el, name))
                if not pick_random:
                    low = name.lower()
                    score = sum(1 for tok in tokens if tok in low)
                    if score > 0:
                        candidates.append((score, win, el, name))

        if pick_random:
            if not all_tabs:
                return {"ok": False, "browser": key, "error": f"No open tabs found in {key}."}
            import random
            win, el, matched_name = random.choice(all_tabs)
        elif not candidates:
            return {"ok": False, "browser": key, "error": f"No open tab matched '{query}'.", "available_tabs": all_titles[:20]}
        else:
            candidates.sort(key=lambda item: item[0], reverse=True)
            _, win, el, matched_name = candidates[0]
        try:
            win.SetActive()
            win.SetFocus()
        except Exception:
            pass
        tab_ctrl = ui.Control.CreateControlFromElement(el)
        try:
            tab_ctrl.GetSelectionItemPattern().Select()
        except Exception:
            try:
                tab_ctrl.GetInvokePattern().Invoke()
            except Exception as exc:
                return {"ok": False, "matched_tab": matched_name[:180], "error": f"Could not select tab: {exc}"}

        out: dict = {
            "ok": True,
            "browser": key,
            "matched_tab": matched_name[:180],
            "switched": True,
        }
        if playback in {"play", "pause"} or fullscreen:
            time.sleep(0.35)
            out["media"] = steer(key, playback=playback, fullscreen=bool(fullscreen), timeout=4)
        return out
    except Exception as exc:
        return {"ok": False, "browser": key, "error": f"Could not switch {key} tab: {exc}"}
