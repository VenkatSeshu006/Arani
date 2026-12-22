from unittest.mock import Mock
from types import SimpleNamespace

import pytest

from core.llm import AraniLLM
from core.router import AraniRouter
from core.frontdoor import handle_message
from tools.web_intelligence import WebIntelligence
from tests.test_web_intelligence import FakeHTTPResponse


@pytest.mark.parametrize("text", ["What is next?", "Explain code quality", "What is a browser tab?",
                                  "What is the volume of a sphere?", "Review my resume"])
def test_questions_are_not_desktop_commands(text):
    assert (AraniRouter().match_rules(text) or {}).get("feature") != "desktop_automation"


def test_cold_load_is_not_failure(monkeypatch):
    llm = object.__new__(AraniLLM)
    llm.model_id = "qwen2.5-1.5b-instruct-generic-gpu:4"
    llm.base_url = "http://127.0.0.1:1234/v1"
    llm.client = Mock()
    llm.client.chat.completions.create.side_effect = [ValueError("400 model not loaded"), "ok"]
    llm._ensure_model_loaded = Mock(return_value=True)
    llm._unload_model = Mock()
    monkeypatch.setattr(AraniLLM, "_active_local_model", "qwen2.5-0.5b-instruct-generic-gpu:4")
    log = Mock()
    monkeypatch.setattr("Telemetry.record_event", log)
    assert llm._create_completion_with_autoload({}) == "ok"
    llm._unload_model.assert_not_called()
    log.assert_not_called()
    llm.client.chat.completions.create.side_effect = ValueError("bad request")
    with pytest.raises(ValueError):
        llm._create_completion_with_autoload({})
    log.assert_called_once()


def test_crawl_resume_and_index(tmp_path, monkeypatch):
    seed = "https://docs.example/"
    pages = {
        seed+"robots.txt": ("text/plain", "User-agent: *\nDisallow: /private\n"),
        seed+"sitemap.xml": ("application/xml", "<urlset><url><loc>"+seed+"guide</loc></url></urlset>"),
        seed: ("text/html", '<p>Opening page</p><a href="/private">hidden</a><a href="/alias">copy</a>'),
        seed+"guide": ("text/html", '<p>Indigo release manual</p><a href="/deep">test</a>'),
        seed+"alias": ("text/html", '<p>Indigo release manual</p><a href="/deep">test</a>'),
    }
    calls = []
    def fetch(self, url, addresses):
        calls.append(url)
        mime, body = pages[url]
        return Mock(), FakeHTTPResponse(200, {"Content-Type": mime}, body.encode())
    monkeypatch.setattr(WebIntelligence, "_pinned_request", fetch)
    monkeypatch.setattr(WebIntelligence, "inspect_url_safety", lambda self, url: {"safe": True})
    hub = SimpleNamespace(arani_root=tmp_path, config={"crawler": {"max_depth": 1},
        "security": {"allow_network": True, "web_research_enabled": True}})
    first = handle_message("crawl "+seed+" 1 page", hub=hub)
    assert first["result"]["pending"] == 3, first
    second = handle_message("crawl "+seed, hub=hub)
    assert second["result"]["duplicates"] == 1, second
    assert seed+"private" not in calls and seed+"deep" not in calls
    assert seed+"guide" in handle_message("search knowledge Indigo", hub=hub)["answer"]
    assert handle_message("refresh "+seed, hub=hub)["result"]["unchanged"] == 2
    from core.scheduler.store import SchedulerStore
    for _ in range(2):
        scheduled = handle_message("crawl "+seed+" daily", hub=hub)
        assert scheduled["status"] == "completed", scheduled
    jobs = SchedulerStore(tmp_path / "data/arani_scheduler.db").list_jobs()
    assert len(jobs) == 1 and jobs[0].metadata["mechanical_kind"] == "crawl"


def test_oauth_ignores_unrelated_browser_requests(tmp_path, monkeypatch):
    import urllib.request
    from urllib.parse import urlsplit, parse_qs
    from urllib.error import HTTPError
    from core import oauth_connect

    def simulate_browser(url, **kwargs):
        params = parse_qs(urlsplit(url).query)
        endpoint = params["redirect_uri"][0]
        for invalid in [endpoint.replace("/callback", "/favicon.ico"), endpoint+"?state=wrong"]:
            with pytest.raises(HTTPError):
                urllib.request.urlopen(invalid, timeout=3)
        with urllib.request.urlopen(endpoint+"?state="+params["state"][0]+"&code=test", timeout=3) as response:
            assert response.status == 200
        return True

    monkeypatch.setattr(oauth_connect.webbrowser, "open", simulate_browser)
    monkeypatch.setattr(oauth_connect, "exchange_code_for_token", lambda *a, **kw: {"access_token": "mock"})
    monkeypatch.setattr(oauth_connect, "save_env_var", Mock())
    result = oauth_connect.start_browser_oauth("gmail", tmp_path, client_id="test", timeout_seconds=5)
    assert result["ok"], result


def test_forget_scopes_and_profile(tmp_path):
    from tools.memory_tools import MemoryTools
    from memory.manager import MemoryManager

    db = MemoryManager(tmp_path / "test.db")
    tool = MemoryTools(lambda: db)
    private = db.remember("Deploy Indigo on Friday", category="fact", project="alpha")
    personal = db.remember("I prefer Indigo deployments on Monday", category="preference")
    db.remember("Deploy Indigo on Tuesday", category="fact")
    db.consolidate_dreams(min_score=0)
    profile = (tmp_path / "MEMORY.md").read_text("utf8")
    assert "Friday" not in profile
    assert "Tuesday" not in profile
    assert "Monday" in profile
    with pytest.raises(ValueError):
        tool.manage_memory("forget", query="Indigo")
    assert tool.manage_memory("forget", memory_id=personal)["removed_from_memory_md"] == 1
    assert tool.manage_memory("forget", query="Tuesday")["deleted_db"]
    assert db.store.get_memory(private)
    assert not db.fts_recall("Monday")["memories"]
