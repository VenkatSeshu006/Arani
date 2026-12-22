import os
from unittest.mock import patch

import pytest

from tools.browser_intelligence import BrowserIntelligence


def test_rejects_unknown_browser():
    tool = BrowserIntelligence()
    result = tool.render_webpage("https://example.com", browser="safari")
    assert result["success"] is False
    assert "chromium or firefox" in result["error"]


def test_blocks_unsafe_initial_url():
    tool = BrowserIntelligence()
    result = tool.render_webpage("http://127.0.0.1")
    assert result["success"] is False


def test_browser_render_smoke_chromium():
    tool = BrowserIntelligence()
    result = tool.render_webpage("https://example.com", browser="chromium")
    if not result["success"] and ("Executable doesn't exist" in result.get("error", "") or "Hostname resolution failed." in result.get("error", "") or os.environ.get("CI")):
        pytest.skip(result.get("error", "Playwright chromium unavailable"))
    assert result["success"] is True, result.get("error")
    assert result["title"] == "Example Domain"
    assert "This domain is for use in documentation examples" in result["content"]


def test_browser_render_smoke_firefox():
    tool = BrowserIntelligence()
    result = tool.render_webpage("https://example.com", browser="firefox")
    if not result["success"] and ("Executable doesn't exist" in result.get("error", "") or "Hostname resolution failed." in result.get("error", "") or os.environ.get("CI")):
        pytest.skip(result.get("error", "Playwright firefox unavailable"))
    assert result["success"] is True, result.get("error")
    assert result["title"] == "Example Domain"

# ARANI_BROWSER_SECURITY_TESTS
from types import SimpleNamespace
from unittest.mock import Mock


class _FakeRequest:
    def __init__(self, url):
        self.url = url


class _FakeRoute:
    def __init__(self, url):
        self.request = _FakeRequest(url)
        self.aborted = False
        self.continued = False

    def abort(self):
        self.aborted = True

    def continue_(self):
        self.continued = True


class _FakeLocator:
    def evaluate_all(self, _script):
        return []

    def inner_text(self, timeout=None):
        return "Fake rendered content"


class _FakeWebSocketRoute:
    def __init__(self, url="wss://example.com/socket"):
        self.url = url
        self.closed = False
    def close(self, code=1000, reason=None):
        self.closed = True
        self.code = code
        self.reason = reason


class _FakePage:
    def __init__(self, requests, final_url):
        self.requests = requests
        self.url = final_url
        self.route_handler = None
        self.websocket_handler = None

    def route(self, _pattern, handler):
        self.route_handler = handler

    def route_web_socket(self, _pattern, handler):
        self.websocket_handler = handler

    def goto(self, _url, wait_until=None, timeout=None):
        self.routes = [_FakeRoute(url) for url in self.requests]
        for route in self.routes:
            self.route_handler(route)

    def wait_for_timeout(self, _milliseconds):
        pass

    def title(self):
        return "Fake Page"

    def locator(self, _selector):
        return _FakeLocator()


class _FakeContext:
    def __init__(self, page):
        self.page = page
        self.kwargs = None

    def new_page(self):
        return self.page

    def close(self):
        pass


class _FakeBrowser:
    def __init__(self, context):
        self.context = context
        self.kwargs = None

    def new_context(self, **kwargs):
        self.kwargs = kwargs
        return self.context

    def close(self):
        pass


class _FakeEngine:
    def __init__(self, browser):
        self.browser = browser

    def launch(self, headless=True):
        return self.browser


class _FakePlaywrightManager:
    def __init__(self, fake_playwright):
        self.fake_playwright = fake_playwright

    def __enter__(self):
        return self.fake_playwright

    def __exit__(self, exc_type, exc_value, traceback):
        return False


def _run_browser_mock(request_urls, final_url="https://example.com/"):
    page = _FakePage(request_urls, final_url)
    context = _FakeContext(page)
    browser = _FakeBrowser(context)

    fake_playwright = SimpleNamespace(
        chromium=_FakeEngine(browser),
        firefox=_FakeEngine(browser),
    )

    tool = BrowserIntelligence()
    tool.web.inspect_url_safety = Mock(
        side_effect=lambda url: {
            "safe": not ("127.0.0.1" in url or "localhost" in url),
            "reason": "Unsafe test URL",
        }
    )

    with patch(
        "tools.browser_intelligence.sync_playwright",
        return_value=_FakePlaywrightManager(fake_playwright),
    ):
        result = tool.render_webpage("https://example.com/", browser="chromium")

    return result, browser, page


def test_browser_blocks_unsafe_subresource_and_reports_it():
    result, _browser, page = _run_browser_mock([
        "https://example.com/",
        "http://127.0.0.1/secret",
    ])

    assert page.routes[0].continued is True
    assert page.routes[1].aborted is True
    assert result["success"] is True
    assert result["blocked_request_count"] == 1
    assert result["blocked_requests"][0]["url"] == "http://127.0.0.1/secret"
    assert result["blocked_requests"][0]["reason"] == "Unsafe test URL"


def test_browser_blocks_requests_over_limit_and_reports_reason():
    request_urls = [
        f"https://example.com/resource/{index}"
        for index in range(BrowserIntelligence.MAX_REQUESTS + 1)
    ]

    result, _browser, page = _run_browser_mock(request_urls)

    assert all(route.continued for route in page.routes[:150])
    assert page.routes[150].aborted is True
    assert result["blocked_request_count"] == 1
    assert result["blocked_requests"][0]["reason"] == "Request limit exceeded."


def test_browser_context_blocks_service_workers():
    result, browser, _page = _run_browser_mock([
        "https://example.com/",
    ])

    assert result["success"] is True
    assert browser.kwargs["service_workers"] == "block"
    assert browser.kwargs["accept_downloads"] is False
    assert browser.kwargs["java_script_enabled"] is True



def test_browser_blocks_websocket_connections():
    result, _browser, page = _run_browser_mock([
        "https://example.com/",
    ])
    assert result["success"] is True
    assert page.websocket_handler is not None
    websocket = _FakeWebSocketRoute()
    page.websocket_handler(websocket)
    assert websocket.closed is True


def test_browseros_auto_selection_and_launch_fallback(monkeypatch):
    tool = BrowserIntelligence()
    monkeypatch.setattr(tool, "browseros_path", lambda: "managed/chrome.exe")
    render = Mock(side_effect=[{"success": False, "launch_failed": True},
                               {"success": True, "browser": "chromium"}])
    monkeypatch.setattr(tool, "_render_webpage", render)
    assert tool.render_webpage("https://example.org")["browser"] == "chromium"
    assert [call.args[1] for call in render.call_args_list] == ["browseros", "chromium"]
    render.side_effect = [{"success": False, "error": "URL blocked."}]
    assert not tool.render_webpage("http://localhost")["success"]
    assert render.call_count == 3


def test_browseros_explicit_still_checks_url():
    result = BrowserIntelligence().render_webpage("http://127.0.0.1", "browseros")
    assert not result["success"] and "launch_failed" not in result
