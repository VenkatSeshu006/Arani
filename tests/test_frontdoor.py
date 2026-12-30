"""Tests for core/frontdoor.py (7 lanes), Telegram 3500-char splitting, and cloud rate-limit cooldown."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path
import threading
import time
from types import SimpleNamespace

from core.frontdoor import handle_message
from core.gateway import AraniGatewayHub
from core.llm import AraniLLM
from core.scheduler.store import SchedulerStore


class _ChatSpyLLM:
    def __init__(self, reply: str = "Brief answer."):
        self.model_id = "qwen2.5-0.5b-instruct-generic-gpu:4"
        self.last_model_used = self.model_id
        self.reply = reply
        self.calls: list[dict] = []

    def generate(self, **kwargs):
        self.calls.append(kwargs)
        return self.reply


def _hub(tmp_path: Path, llm=None, orch_factory=None) -> AraniGatewayHub:
    cfg = {
        "model": {
            "chat_model": "qwen2.5-0.5b-instruct-generic-gpu:4",
            "task_model": "qwen2.5-coder-3b-instruct-generic-gpu:2",
            "name": "qwen2.5-coder-3b-instruct-generic-gpu:2",
            "cloud": {"enabled": True, "provider": "groq"},
        },
        "security": {"allow_network": True, "allow_workspace_only": True},
        "channels": {"telegram": {"allowed_user_ids": [1001]}},
    }
    return AraniGatewayHub(
        arani_root=tmp_path,
        config=cfg,
        llm_factory=lambda **kw: llm or _ChatSpyLLM(),
        orchestrator_factory=orch_factory,
    )


def test_standalone_calculation_skips_models_and_records_history(tmp_path):
    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)
    events = []
    for question, expected in [
        ("Calculate 25 multiplied by 17", "425"),
        ("What is (3 plus 5) divided by 2?", "4"),
        ("Compute -2.5 × 3", "-7.5"),
    ]:
        result = hub.handle_request(question, conversation_id="math", event_callback=events.append)
        assert result["answer"] == expected
        assert events[-1]["model"] == "calculator"
    assert not spy.calls
    assert hub.constraint_ledger.conversation_history("math")[-1]["content"] == "-7.5"


def test_calculator_leaves_compound_requests_to_router():
    from tools.calculator import SafeCalculator

    calculator = SafeCalculator()
    assert calculator.answer_request("Calculate 2 + 2 and write a file") is None
    assert calculator.answer_request("Calculate 2 ** 999999") is None
    assert calculator.answer_request("What is 50% of 100?") is None


def test_lane1_commands_deterministic_no_llm(tmp_path):
    AraniLLM.clear_cache()
    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)

    start = handle_message("/start", "telegram", 1001, hub=hub)
    assert start["lane"] == 1
    assert "Welcome" in start["answer"]
    assert "5." in start["answer"]

    hlp = handle_message("/help", "cli", "local", hub=hub)
    assert hlp["lane"] == 1 and "/status" in hlp["answer"]

    st = handle_message("/status", "api", "u1", hub=hub, foundry_status_fn=lambda: {"running": True, "state": "ready"})
    assert st["lane"] == 1
    assert "Foundry: up" in st["answer"]
    assert "qwen2.5-0.5b" in st["answer"]
    assert "Cloud: on" in st["answer"]

    ev = threading.Event()
    canc = handle_message("/cancel", "cli", "local", hub=hub, cancel_event=ev)
    assert canc["lane"] == 1 and canc["status"] == "cancelled" and ev.is_set()
    assert spy.calls == []


def test_lane2_acknowledgements_canned_no_model(tmp_path):
    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)
    for msg in ("ok", "alright", "thanks!", "cool", "got it"):
        res = handle_message(msg, "telegram", 1001, hub=hub)
        assert res["lane"] == 2
        assert res["answer"]
    assert spy.calls == []


def test_lane3_capabilities_from_registered_tools_and_skills_no_model(tmp_path):
    spy = _ChatSpyLLM()
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "web_intelligence.py").write_text("", encoding="utf-8")
    (tmp_path / "skills" / "library").mkdir(parents=True)
    (tmp_path / "skills" / "library" / "github.md").write_text("", encoding="utf-8")
    hub = _hub(tmp_path, llm=spy)

    res = handle_message("what can you do?", "cli", "local", hub=hub)
    assert res["lane"] == 3
    assert "Debug Python" in res["answer"]
    tools = handle_message("list tools", "cli", "local", hub=hub)["answer"]
    assert "web_intelligence" not in tools and "run_pytest" in tools
    assert "github" not in handle_message("list skills", "cli", "local", hub=hub)["answer"]
    for prompt in ("okay, what can you do for me", "also i would like to know how can you assist me"):
        assert handle_message(prompt, "cli", "local", hub=hub)["answer"] == res["answer"]
        assert hub.handle_request(prompt, mode="chat")["answer"] == res["answer"]
    assert spy.calls == []


def test_lane4_reminders_nl_cron_defaults_0900_and_delivers_to_chat(tmp_path):
    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)
    fixed_now = datetime(2026, 12, 7, 10, 0).astimezone()

    res = handle_message(
        "remind me tomorrow to pay invoices",
        "telegram",
        1001,
        hub=hub,
        now=fixed_now,
    )
    assert res["lane"] == 4
    assert res["answer"].startswith("Reminder set for ")
    assert "09:00" in res["answer"]
    assert "pay invoices" in res["answer"]
    assert spy.calls == []

    jobs = SchedulerStore(tmp_path / "data" / "arani_scheduler.db").list_jobs()
    assert len(jobs) == 1
    assert jobs[0].metadata["delivery_channel"] == "telegram"
    assert jobs[0].metadata["delivery_target"] == "1001"
    assert jobs[0].metadata["payload_type"] == "reminder"

    res2 = handle_message(
        "can you remind me tomorrow morning 9:00AM to join an online meet",
        "telegram",
        1001,
        hub=hub,
        now=fixed_now,
    )
    assert res2["lane"] == 4
    assert "09:00" in res2["answer"]
    assert "defaulted" not in res2["answer"]
    assert "join an online meet" in res2["answer"]


def test_lane5_web_questions_always_list_sources_and_never_verified_without_source(tmp_path):
    spy = _ChatSpyLLM("Summary bullet [1].")
    hub = _hub(tmp_path, llm=spy)

    with_src = handle_message(
        "latest news about Python",
        "telegram",
        1001,
        hub=hub,
        web_search_fn=lambda q, n: {
            "results": [{"title": "Python Release", "date": datetime.now().date().isoformat(), "url": "https://python.org/news", "snippet": "New release"}]
        },
    )
    assert with_src["lane"] == 5
    assert "https://python.org/news" in with_src["answer"]
    assert len(with_src["sources"]) == 1

    no_src = handle_message(
        "about Acme Unknown Corp",
        "cli",
        "local",
        hub=hub,
        web_search_fn=lambda q, n: {"results": []},
    )
    assert no_src["lane"] == 5
    assert no_src["sources"] == []
    assert "verified" not in no_src["answer"].lower().replace("unable to verify", "")

    info_res = handle_message(
        "need help to find information about llm models",
        "telegram",
        1001,
        hub=hub,
        web_search_fn=lambda q, n: {
            "results": [{"title": "LLM Guide", "url": "https://example.com/llm", "snippet": "Overview of LLMs"}]
        },
    )
    assert info_res["lane"] == 5
    assert "https://example.com/llm" in info_res["answer"]

    seen_queries = []

    def _capture_search(q, n):
        seen_queries.append(q)
        return {"results": [{"title": "TG Clients", "url": "https://example.com/tg", "snippet": "Find clients"}]}

    conv_res = handle_message(
        "that's funny, give me information about telegram marketing area..... I mean i want to know how i can find clients for my freelance works",
        "telegram",
        1001,
        hub=hub,
        web_search_fn=_capture_search,
    )
    assert conv_res["lane"] == 5
    assert "that's funny" not in seen_queries[0].lower()
    assert "....." not in seen_queries[0]
    assert "telegram marketing" in seen_queries[0].lower()


def test_lane6_plain_chat_uses_05b_300_tokens_and_splits_telegram(tmp_path):
    long_text = ("word " * 900).strip()
    spy = _ChatSpyLLM(long_text)
    hub = _hub(tmp_path, llm=spy)

    res = handle_message("Explain recursion simply", "telegram", 1001, hub=hub)
    assert res["lane"] == 6
    assert spy.calls[0]["max_tokens"] == 300
    assert "You are Arani" in spy.calls[0]["system_prompt"]
    assert "Never invent task lists" in spy.calls[0]["system_prompt"]
    assert len(res["chunks"]) >= 2
    assert all(len(c) <= 3500 for c in res["chunks"])

    # Second turn in same telegram chat includes prior turn in prompt
    handle_message("Why does that matter?", "telegram", 1001, hub=hub)
    assert "Explain recursion simply" in spy.calls[1]["prompt"]

    # New AraniGatewayHub instance (simulating daemon restart) still reads full SQLite chat history
    spy2 = _ChatSpyLLM("Summary.")
    hub2 = _hub(tmp_path, llm=spy2)
    handle_message("can you summarize our conversation", "telegram", 1001, hub=hub2)
    assert "Explain recursion simply" in spy2.calls[0]["prompt"]
    assert "Why does that matter?" in spy2.calls[0]["prompt"]


def test_lane7_everything_else_uses_agent_loop_restricted_for_channels(tmp_path):
    seen = []

    class _FakeOrch:
        def run(self, text, context=None, thread_id=None):
            seen.append(context or {})
            return {"status": "completed", "answer": "Created."}

    hub = _hub(tmp_path, orch_factory=_FakeOrch)
    res = handle_message("Create app.py in workspace", "telegram", 1001, hub=hub)
    assert res["lane"] == 7
    assert res["status"] == "completed"
    assert seen[0]["restricted_mode"] is True


def test_cloud_rate_limit_remembers_reset_and_logs_real_model(monkeypatch, caplog):
    AraniLLM._cloud_rate_limit_until.clear()
    cloud_url = "https://api.groq.com/openai/v1"

    class _RateLimitErr(Exception):
        def __init__(self):
            super().__init__("Error code: 429 - rate limit exceeded")
            self.response = SimpleNamespace(headers={"retry-after": "25"})

    calls = []

    class _FakeCompletions:
        def __init__(self, endpoint):
            self.endpoint = endpoint

        @property
        def with_raw_response(self):
            def _create(**kw):
                calls.append(("cloud_raw", kw["model"]))
                raise _RateLimitErr()
            return SimpleNamespace(create=_create)

        def create(self, **kw):
            calls.append(("local", kw["model"]))
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="local ok"))])

    def _fake_init(self, model_name=None, base_url=None, role=None, force_local=False, **kw):
        self.role = role
        if force_local:
            self.base_url = "http://127.0.0.1:64733/v1"
        else:
            self.base_url = base_url or "http://127.0.0.1:64733/v1"
        self.model_id = (
            "qwen2.5-0.5b-local"
            if self.base_url.startswith("http://127.0.0.1")
            else (model_name or "llama-3.3-70b-versatile")
        )
        self.api_key = "k"
        self.default_model_pattern = ""
        self.available_models = []
        self.client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions(self.base_url)))

    monkeypatch.setattr(AraniLLM, "__init__", _fake_init)
    monkeypatch.setattr(AraniLLM, "is_local_endpoint", lambda self: self.base_url.startswith("http://127.0.0.1"))

    caplog.set_level(logging.INFO, logger="core.llm")
    llm = AraniLLM(model_name="llama-3.3-70b-versatile", base_url=cloud_url)
    llm._create_completion_with_autoload({"model": "llama-3.3-70b-versatile", "messages": []})
    assert AraniLLM.is_cloud_rate_limited(cloud_url) is True
    assert llm.last_model_used == "qwen2.5-0.5b-local"

    # Second call during cooldown skips cloud completely and goes straight to local
    calls.clear()
    llm._create_completion_with_autoload({"model": "llama-3.3-70b-versatile", "messages": []})
    assert calls == [("local", "qwen2.5-0.5b-local")]
    assert "qwen2.5-0.5b-local" in caplog.text
    AraniLLM._cloud_rate_limit_until.clear()


def test_outer_request_takes_priority_over_embedded_commands(tmp_path):
    llm = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=llm)
    for prompt in (
        "How do I create a plugin?",
        "Explain how to set a reminder",
        "Don't open Chrome, just explain what it does",
        "Explain how web search works",
        "Explain why git status failed",
        "What is the difference between a daily reminder and a timer?",
    ):
        result = handle_message(prompt, "api", hub=hub)
        assert result["lane"] == 6, prompt
        assert result["answer"] == llm.reply
    assert len(llm.calls) == 6


def test_mixed_instruction_classified_once_without_shortcuts(tmp_path, monkeypatch):
    prompt = "Don't search for the latest news, check my workspace instead"
    llm = _ChatSpyLLM('{"lane":"task"}')
    hub = _hub(tmp_path, llm=llm)
    calls = []

    def capture(text, **kwargs):
        calls.append((text, kwargs["mode"]))
        return {"intent": "TASK", "status": "completed"}

    monkeypatch.setattr(hub, "handle_request", capture)
    assert handle_message(prompt, "api", hub=hub)["lane"] == 7
    assert calls == [(prompt, "agent")]
    assert [call["prompt"] for call in llm.calls] == [prompt]

    for reply in ('{"lane":"web_search","query":"news"}', "invalid"):
        llm.reply = reply
        result = handle_message(prompt, "api", hub=hub)
        assert result["intent"] == "CLARIFY"
    llm.reply = '{"intent":"TASK","feature":"web_research"}'
    hub.intent_router.llm = llm
    result = handle_message(prompt, "api", hub=hub, task_handler=capture)
    assert result["intent"] == "CLARIFY"
    assert len(calls) == 1


def test_workspace_work_reaches_agent_intact(tmp_path, monkeypatch):
    hub = _hub(tmp_path, llm=_ChatSpyLLM("invalid classifier response"))
    calls = []

    def capture(text, **kwargs):
        calls.append((text, kwargs["mode"]))
        return {"intent": "TASK", "status": "completed"}

    monkeypatch.setattr(hub, "handle_request", capture)
    for prompt in (
        "Review the latest changes in my repo",
        "Don't search the web, just review the latest changes in my repo",
        "Write a Python script that prints 'remind me tomorrow'",
        "Fix the bug in router.py that breaks the phrase 'create a plugin'",
        "Search for TODO in my repo",
        "Search for TODO in app.py",
        "Build a news dashboard",
        "Write a script to find clients",
        "How is everything going? Run pytest",
        "Fix my login bug",
    ):
        result = handle_message(prompt, "api", hub=hub)
        assert result["lane"] == 7, prompt
        assert calls.pop() == (prompt, "agent")


def test_json_intent_router_handles_natural_phrasing_without_regex(tmp_path):
    class _JsonRouterLLM:
        model_id = "qwen2.5-0.5b-instruct-generic-gpu:4"
        last_model_used = model_id

        def __init__(self, responses):
            self._responses = list(responses)

        def generate(self, **kwargs):
            return self._responses.pop(0)

    fixed_now = datetime(2026, 12, 7, 10, 0).astimezone()

    # 1. Natural reminder phrasing that misses regexes
    hub_rem = _hub(tmp_path, llm=_JsonRouterLLM(['{"lane":"reminder","when":"tomorrow 10am","task":"dentist","query":""}']))
    res_rem = handle_message("yo ping me tomorrow 10am about dentist", "telegram", 1001, hub=hub_rem, now=fixed_now)
    assert res_rem["lane"] == 4
    assert "10:00" in res_rem["answer"]
    assert "dentist" in res_rem["answer"]

    # 2. Natural web question with clean extracted query
    hub_web = _hub(tmp_path, llm=_JsonRouterLLM([
        '{"lane":"web_search","when":"","task":"","query":"telegram marketing freelance clients"}',
        "Use niche channels [1].",
    ]))
    seen_q = []
    res_web = handle_message(
        "look into freelance clients via telegram",
        "telegram",
        1001,
        hub=hub_web,
        web_search_fn=lambda q, n: seen_q.append(q) or {"results": [{"title": "TG", "url": "https://example.com/tg", "snippet": "Tip"}]},
    )
    assert res_web["lane"] == 5
    assert seen_q == ["telegram marketing freelance clients"]
    assert "https://example.com/tg" in res_web["answer"]


def test_action_request_with_search_verb_does_not_hijack_to_lane5(tmp_path):
    class _FakeOrch:
        def run(self, text, context=None, thread_id=None):
            return {"status": "completed", "answer": "Tracked."}

    hub = _hub(tmp_path, orch_factory=_FakeOrch)
    res = handle_message(
        "I want you to search and pitch for clients through telegram and give me an update daily",
        "telegram",
        1001,
        hub=hub,
    )
    assert res["lane"] != 5


def test_setup_plugin_question_routes_to_question_and_not_developer_stages():
    from core.router import AraniRouter
    from core.workflow_evidence import DeveloperStageTracker

    prompt = "okay how do i set that up do we have any plugins or opesource things to add, give me a list i will try to take a descision"
    routed = AraniRouter(llm=None).classify(prompt)
    assert routed["intent"] == "QUESTION"

    tracker = DeveloperStageTracker(prompt)
    assert tracker.is_developer_task is False
    assert tracker.required == []


def test_capability_question_handles_right_now_and_lists_skills():
    from core.frontdoor import capability_question, handle_message

    assert capability_question("what skills do you have right now") is True
    assert capability_question("what tools do you have currently?") is True
    res = handle_message("what skills do you have right now", "cli", "local")
    assert res["lane"] == 3
    assert "Skill guides" in res["answer"]


def test_lane6_system_prompt_grounds_direct_multilingual_chat(tmp_path):
    spy = _ChatSpyLLM("Yes, I can chat in English, Hindi, and Telugu.")
    hub = _hub(tmp_path, llm=spy)
    res = handle_message("no i mean like telugu hindi english", "cli", "local", hub=hub)
    assert res["lane"] == 6
    assert "first person" in spy.calls[0]["system_prompt"]
    assert "Hindi and Telugu" in spy.calls[0]["system_prompt"]


def test_tell_me_about_me_stays_in_lane6_with_profile_context(tmp_path):
    mem_dir = tmp_path / "memory"
    mem_dir.mkdir(parents=True, exist_ok=True)
    (mem_dir / "USER.md").write_text("# User\n- Name: Alex\n- Building Arani\n", encoding="utf-8")

    spy = _ChatSpyLLM("You are Alex, building Arani.")
    hub = _hub(tmp_path, llm=spy)
    res = handle_message("tell me about me", "cli", "local", hub=hub)
    assert res["lane"] == 6
    assert "Alex" in spy.calls[0]["system_prompt"]


def test_access_check_mail_returns_truthful_lane3_without_llm(tmp_path):
    res = handle_message("Do you have access to my mail", "cli", "local")
    assert res["lane"] == 3
    assert res["answer"].startswith("No —")
    assert "email" in res["answer"].lower()


def test_teach_me_question_routes_to_question_not_clarify():
    from core.router import AraniRouter

    routed = AraniRouter(llm=None).classify("can you teach me about quntum entanglement with a simpler example")
    assert routed["intent"] == "QUESTION"


def test_conversational_acknowledgments_route_to_chat_not_clarify():
    from core.router import AraniRouter

    router = AraniRouter(llm=None)
    for msg in ("alright that makes sence", "makes sense", "good point", "appreciate it", "fair enough", "Cool thanx..."):
        assert router.classify(msg)["intent"] == "CHAT"


def test_open_youtube_plays_matched_video_or_search_in_browser(monkeypatch):
    import webbrowser
    from core.frontdoor import handle_message

    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda u: opened.append(u) or True)

    class _FakeHub:
        config = {"security": {"allow_network": True, "web_research_enabled": True}}

    res = handle_message(
        "can you open youtube and play ben10 classic first episode for me",
        "cli",
        "local",
        hub=_FakeHub(),
        web_search_fn=lambda q, n: {"results": [{"title": "Ben 10 Classic Ep 1", "url": "https://www.youtube.com/watch?v=abc123"}]},
    )
    assert res["status"] == "completed"
    assert opened == ["https://www.youtube.com/watch?v=abc123"]
    assert "Ben 10 Classic Ep 1" in res["answer"]


def test_phishing_url_blocked_and_safe_link_inspected(monkeypatch):
    import webbrowser
    from core.frontdoor import handle_message
    from tools.web_intelligence import WebIntelligence

    monkeypatch.setattr(webbrowser, "open", lambda u: (_ for _ in ()).throw(AssertionError("should not open unsafe URL")))

    class _FakeHub:
        config = {"security": {"allow_network": True, "web_research_enabled": True}}

    # Phishing / homograph URL is blocked before opening
    bad = handle_message("open https://xn--pple-43d.com/login", "cli", "local", hub=_FakeHub())
    assert bad["status"] == "needs_review"
    assert "blocked" in bad["answer"].lower()

    # Inspecting content inside a safe link runs safety check + fetch_webpage
    monkeypatch.setattr(WebIntelligence, "inspect_url_safety", lambda self, u: {"safe": True, "reason": "ok"})
    monkeypatch.setattr(WebIntelligence, "fetch_webpage", lambda self, u: {"success": True, "title": "Example", "content": "Hello from link."})
    good = handle_message("check what is inside https://example.com/page", "cli", "local", hub=_FakeHub())
    assert good["status"] == "completed"
    assert "Hello from link." in good["answer"]


def test_deeper_research_and_pronoun_followup_route_and_clean_query():
    from core.frontdoor import _clean_web_query
    from core.router import AraniRouter

    prompt = "try a deeper research, i know only a little bit of information but they have done some event at hyd telangana inviting rahul gandhi as well"
    routed = AraniRouter(llm=None).classify(prompt)
    assert routed["intent"] == "TASK"
    assert routed["feature"] == "web_research_deep"

    cleaned = _clean_web_query(prompt)
    assert "deeper research" not in cleaned.lower()
    assert "rahul gandhi" in cleaned.lower()


def test_play_using_youtube_and_brave_followup_resolution(monkeypatch):
    import webbrowser
    from core.frontdoor import handle_message

    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda u: opened.append(u) or True)

    class _FakeLedger:
        def conversation_history(self, conv_id, limit=4):
            return [{"role": "user", "content": "can you play pichi premalo song from rukmini movie using youtube"}]

    class _FakeHub:
        config = {"security": {"allow_network": True, "web_research_enabled": True}}
        constraint_ledger = _FakeLedger()

    res1 = handle_message(
        "can you play pichi premalo song from rukmini movie using youtube",
        "cli",
        "local",
        hub=_FakeHub(),
        web_search_fn=lambda q, n: {"results": [{"title": "Pichi Premalo", "url": "https://www.youtube.com/watch?v=xyz987"}]},
    )
    assert res1["status"] == "completed"
    assert opened[-1] == "https://www.youtube.com/watch?v=xyz987"

    res2 = handle_message(
        "open and play that song using brave browser",
        "cli",
        "local",
        hub=_FakeHub(),
        web_search_fn=lambda q, n: {"results": [{"title": "Pichi Premalo", "url": "https://www.youtube.com/watch?v=xyz987"}]},
    )
    assert res2["status"] == "completed"
    assert opened[-1] == "https://www.youtube.com/watch?v=xyz987"


def test_clarify_only_triggers_for_vague_requests_not_normal_chat():
    from core.router import AraniRouter

    class _ClarifyLLM:
        def generate(self, **kw):
            return '{"intent": "CLARIFY", "reason": "unsure"}'

    router = AraniRouter(llm=_ClarifyLLM())
    assert router.classify("not today, will connect later by")["intent"] == "CHAT"
    assert router.classify("fix it")["intent"] == "CLARIFY"
    assert router.classify("do that")["intent"] == "CLARIFY"


def test_underspecified_freelance_client_request_asks_grounded_clarification(tmp_path):
    from core.frontdoor import handle_message

    mem_dir = tmp_path / "memory"
    mem_dir.mkdir(parents=True, exist_ok=True)
    (mem_dir / "MEMORY.md").write_text("## M004 — ExampleCo NX\n- WordPress development\n", encoding="utf-8")

    class _FakeHub:
        arani_root = tmp_path
        config = {"security": {"allow_network": True, "web_research_enabled": True}}

    res = handle_message("can you find me clients for my freelace work", "cli", "local", hub=_FakeHub())
    assert res["intent"] == "CLARIFY"
    assert "ExampleCo NX" in res["answer"]


def test_specified_client_search_uses_multi_route_strategy(tmp_path):
    from core.frontdoor import handle_message

    queries = []

    def fake_search(q, n):
        queries.append(q)
        return {"results": [{"title": f"Lead for {len(queries)}", "url": f"https://example.com/{len(queries)}", "snippet": "Needs WordPress redesign"}]}

    class _FakeHub:
        arani_root = tmp_path
        config = {"security": {"allow_network": True, "web_research_enabled": True}}

    res = handle_message("find WordPress website clients in Hyderabad", "cli", "local", hub=_FakeHub(), web_search_fn=fake_search)
    assert res["status"] == "completed"
    assert res["strategy"] == "clients"
    assert len(queries) == 3
    assert "Outreach pitch angle" in res["answer"]


def test_lowest_price_vague_clarifies_and_specific_uses_multi_route(tmp_path):
    from core.frontdoor import handle_message

    class _FakeHub:
        arani_root = tmp_path
        config = {"security": {"allow_network": True, "web_research_enabled": True}}

    vague = handle_message("find lowest price for a phone", "cli", "local", hub=_FakeHub())
    assert vague["intent"] == "CLARIFY"
    assert "INR" in vague["answer"]

    queries = []

    def fake_search(q, n):
        queries.append(q)
        return {"results": [{"title": "Sony WH-1000XM5 Deal", "url": f"https://store.example/{len(queries)}", "snippet": "Rs 24,990"}]}

    specific = handle_message("find lowest price for Sony WH-1000XM5", "cli", "local", hub=_FakeHub(), web_search_fn=fake_search)
    assert specific["status"] == "completed"
    assert specific["strategy"] == "price"
    assert len(queries) == 3
    assert any("amazon.in" in q for q in queries)


def test_course_search_uses_multi_route_strategy(tmp_path):
    from core.frontdoor import handle_message

    queries = []

    def fake_search(q, n):
        queries.append(q)
        return {"results": [{"title": "FastAPI Course", "url": f"https://learn.example/{len(queries)}", "snippet": "Free FastAPI tutorial"}]}

    class _FakeHub:
        arani_root = tmp_path
        config = {"security": {"allow_network": True, "web_research_enabled": True}}

    res = handle_message("find a free Python FastAPI course", "cli", "local", hub=_FakeHub(), web_search_fn=fake_search)
    assert res["status"] == "completed"
    assert res["strategy"] == "course"
    assert len(queries) == 3
    assert any("coursera.org" in q for q in queries)


def test_clarify_followup_number_and_open_source_index(tmp_path, monkeypatch):
    from core.frontdoor import handle_message

    queries = []

    def fake_search(q, n):
        queries.append(q)
        return {"results": [{"title": "Hyderabad Agency", "url": "https://agency.example/1", "snippet": "WordPress"}]}

    class _FakeHub:
        arani_root = tmp_path
        config = {"security": {"allow_network": True, "web_research_enabled": True}}

    hub = _FakeHub()
    first = handle_message("find me clients", "ui", "owner", hub=hub, web_search_fn=fake_search)
    assert first["intent"] == "CLARIFY"
    assert len(first["options"]) >= 3

    second = handle_message("1", "ui", "owner", hub=hub, web_search_fn=fake_search)
    assert second["status"] == "completed"
    assert second["strategy"] == "clients"
    assert "Open #1 in browser" in second["next_actions"]

    opened_calls = []
    monkeypatch.setattr(
        "tools.web_intelligence.open_url_in_browser",
        lambda url, browser="default", search_fn=None: opened_calls.append((url, browser)) or {
            "success": True, "browser": browser, "title": "Hyderabad Agency", "url": url
        },
    )
    opened = handle_message("open #1 in brave", "ui", "owner", hub=hub)
    assert opened["status"] == "completed"
    assert opened_calls == [("https://agency.example/1", "brave")]


def test_lesson_recall_after_restart_and_chat_guidance(tmp_path):
    first = _hub(tmp_path)
    first.experience_library.record_experience("coding", "repair-test", cue="Python test failures",
        lesson="Check boundary cases before rerunning tests.", evidence="A boundary test failed and passed after repair.")
    spy = _ChatSpyLLM()
    second = _hub(tmp_path, llm=spy)
    for text in ("what lessons did you learn so far", "I meant from the harness",
                 "did you not learn any lessons earlier", "what did you learn from previous sessions?"):
        for channel in ("cli", "api"):
            result = handle_message(text, channel, hub=second)
            assert "Check boundary cases" in result["answer"] and result["lane"] == 1
    assert "Check boundary cases" in second.handle_request("I meant from the harness", mode="chat")["answer"]
    assert not spy.calls
    second.intent_router.classify = lambda _: {"intent": "CHAT"}
    handle_message("Explain Python test failures", "api", hub=second)
    assert "Check boundary cases" in spy.calls[-1]["system_prompt"]
    second.experience_library.forget("coding", "repair-test")
    assert "No saved" in handle_message("what lessons did you learn so far", hub=second)["answer"]


def test_news_replay_filters_indexes_and_never_invents_today(tmp_path):
    spy = _ChatSpyLLM("Web search result #1 could be incorrect")
    hub = _hub(tmp_path, llm=spy)
    today = datetime(2026, 12, 15)
    rows = [
        {"date":"2026-12-15", "url":"https://example.org/topic/fcra", "title":"FCRA Bill news"},
        {"date":"2026-12-16", "url":"https://example.org/future", "title":"FCRA Bill future"},
        {"date":"2026-12-13", "url":"https://example.org/story", "title":"FCRA Bill update"},
        {"date":"2026-12-15", "url":"https://example.org/unrelated", "title":"Another bill"}]
    def news(q, n):
        assert q == "FCRA bill"
        return {"results": rows}
    def replay():
        return handle_message("Okay, since we are starting new can you search for the news on FCRA bill today",
                              hub=hub, now=today, web_search_fn=news, task_handler=lambda **kw: 1/0)
    old = replay()
    assert "couldn't confirm" in old["answer"] and len(old["sources"]) == 1
    rows.append({"date":"2026-12-15","url":"https://example.org/current","title":"FCRA bill committee update"})
    current = replay()
    assert [s["url"] for s in current["sources"]] == ["https://example.org/current"]
    assert not spy.calls


def test_news_disabled_and_browser_fallback(tmp_path, monkeypatch):
    from tools.browser_intelligence import BrowserIntelligence
    from tools.web_intelligence import WebIntelligence
    hub = _hub(tmp_path)
    assert handle_message("news on FCRA bill today", hub=hub)["status"] == "needs_review"
    hub.config["security"]["web_research_enabled"] = True
    monkeypatch.setattr(WebIntelligence, "search_news", lambda *a: {"results":[
        {"date":datetime.now().date().isoformat(), "url":"https://example.org/story", "title":"FCRA bill update"}]})
    monkeypatch.setattr(WebIntelligence, "fetch_webpage", lambda *a: {"success":True,"content":"Enable JS"})
    monkeypatch.setattr(BrowserIntelligence, "render_webpage", lambda *a: {"success":True,
        "browser":"browseros", "content":"The committee reviewed the FCRA bill in detail. " * 4})
    answer = handle_message("news on FCRA bill today", hub=hub)
    assert answer["sources"][0]["read_via"] == "browseros"
    assert "The committee reviewed" in answer["answer"]


def test_news_regional_retry_merges_and_keeps_date_filter(monkeypatch):
    from core.frontdoor import _news_answer
    from types import SimpleNamespace
    monkeypatch.setattr("locale.getlocale", lambda: ("English_India", "1252"))
    calls = []
    def search(query, limit):
        calls.append(query)
        rows = [{"url":"https://example.org/news/item","date":"2026-12-14","title":"FCRA bill committee"}]
        return {"results":rows if query.endswith("India") else []}
    web = SimpleNamespace(news_feed=lambda *_: {"results":[]}, fetch_webpage=lambda url: {"success": True, "content": "Committee reviews FCRA bill. " * 10})
    result = _news_answer("What is the latest news on FCRA bill today?", search, datetime(2026,12,15), web)
    assert calls == ["FCRA bill", "FCRA bill India"]
    assert len(result["sources"]) == 1 and "older" in result["answer"]


def test_news_feed_filters_and_closes_response(monkeypatch):
    from unittest.mock import Mock
    from email.utils import format_datetime
    from tools.web_intelligence import WebIntelligence
    from core.frontdoor import _news_answer
    web = WebIntelligence()
    response, conn = Mock(), Mock()
    response.status = 200
    response.getheader.return_value = "application/xml"
    date = format_datetime(datetime.now(timezone.utc))
    response.read.return_value = f"""<rss><channel>
        <item><title>Battery research update</title><pubDate>{date}</pubDate>
        <link>https://news.google.com/rss/articles/test</link></item>
        <item><title>Battery research bad</title><pubDate>{date}</pubDate>
        <link>http://127.0.0.1</link></item></channel></rss>""".encode()
    monkeypatch.setattr(web, "inspect_url_safety", lambda _: {"safe": True, "addresses": ["192.0.2.1"]})
    monkeypatch.setattr(web, "_pinned_request", lambda *_: (conn, response))
    from datetime import timedelta
    yesterday = (datetime.now() - timedelta(days=1)).date().isoformat()
    old = {"date": yesterday, "title": "Battery research overview", "url": "https://example.org/overview"}
    result = _news_answer("news on battery research today", lambda *_: {"results":[old]}, None, web)
    assert len(result["sources"]) == 1 and "headlines only" in result["answer"]
    conn.close.assert_called_once()
    response.close.assert_called_once()


def test_chat_receives_local_playbook(tmp_path):
    skill = tmp_path / "skills/library/widgets"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: widgets\ndescription: Widget sizes\ntags: [widgets]\n---\nCheck widget sizes.", encoding="utf8")
    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)
    hub.handle_request("Explain widgets", mode="chat")
    assert "Check widget sizes." in spy.calls[-1]["system_prompt"]


def test_gmail_connect_routing_private_followup_and_conversational_skill_selection(tmp_path):
    import arani
    from core.frontdoor import handle_message

    assert arani._resolve_nl_slash_intent("hey, i want to connect with my gmail account") == "/connect gmail"

    skill = tmp_path / "skills/library/widgets"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: widgets\ndescription: Widget sizes\ntags: [widgets]\n---\nCheck widget sizes.",
        encoding="utf8",
    )
    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)

    connect_res = handle_message("hey, i want to connect with my gmail account", "cli", "local", hub=hub)
    assert connect_res["status"] == "completed"
    assert "/connect imap" in connect_res["answer"]

    clarify = handle_message("check my unread emails", "cli", "local", hub=hub)
    assert clarify["intent"] == "CLARIFY"
    followup = handle_message("gmail", "cli", "local", hub=hub)
    assert followup["status"] == "completed"
    assert "/connect imap" in followup["answer"]

    handle_message("Let's talk about widgets", "cli", "local", hub=hub)
    handle_message("What sizes should I use?", "cli", "local", hub=hub)
    assert "Check widget sizes." in spy.calls[-1]["system_prompt"]


def test_conversational_memory_recall_live_integrations_and_multiturn_negotiation(tmp_path):
    from memory.manager import MemoryManager

    mem_dir = tmp_path / "memory"
    mem_dir.mkdir(parents=True)
    mgr = MemoryManager(db_path=mem_dir / "arani_memory.db")
    mgr.remember("Preferred editor is Neovim", category="preference")

    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)
    hub.config["memory"] = {"enabled": True, "terminal_auto_context": True}

    r1 = hub.handle_request("Let's talk about my editor setup", mode="chat", conversation_id="cli:u1")
    assert r1["status"] == "completed"
    assert "Neovim" in spy.calls[-1]["system_prompt"]
    assert "Live integrations:" in spy.calls[-1]["system_prompt"]

    r2 = hub.handle_request("why?", mode="clarify", conversation_id="cli:u1")
    assert r2["status"] == "completed"
    assert "Could you clarify" not in r2["answer"]


def test_spec_kit_sdd_auto_selected_by_intent_and_wired_into_deep_agent(tmp_path):
    from pathlib import Path
    from agents.deep_engineering_agent import DeepEngineeringAgent
    from core.frontdoor import build_conversational_system_prompt
    from skills.loader import SkillLoader
    from skills.selector import SkillSelector

    repo_root = Path(__file__).resolve().parents[1]
    matches = SkillSelector(SkillLoader(repo_root / "skills" / "library")).select(
        "Build and architect a new feature with tasks"
    )
    assert any(m.name == "spec-driven-development" for m in matches)

    prompt = build_conversational_system_prompt(tmp_path, {}, "Build and automate a webhook processor", local=True)
    assert "Spec-Kit SDD mode:" in prompt

    seen_ctx = {}

    class _Dev:
        def run(self, task, context=None):
            seen_ctx.update(context or {})
            return {"status": "completed", "result": "implemented"}

    class _Test:
        def run(self, task, context=None):
            return {"status": "passed", "result": "ok"}

    report = DeepEngineeringAgent(developer=_Dev(), tester=_Test()).run("Implement retry queue", {})
    assert report["status"] == "completed"
    assert report["spec_phases"] == ["specify", "plan", "tasks", "implement", "verify"]
    assert "spec_kit_protocol" in seen_ctx
    assert "paperclip_ops_protocol" in seen_ctx

    ops_matches = SkillSelector(SkillLoader(repo_root / "skills" / "library")).select(
        "Manage our agent team, budgets, and heartbeat tickets"
    )
    assert any(m.name == "paperclip-agent-ops" for m in ops_matches)
    ops_prompt = build_conversational_system_prompt(
        tmp_path, {}, "Delegate tasks across our agent team with budgets and heartbeats", local=True
    )
    assert "Paperclip Agent-Ops mode:" in ops_prompt


def test_windows_desktop_app_and_window_routing_without_browser(tmp_path, monkeypatch):
    import subprocess
    import tools.advanced_desktop_tools as adt
    from core.frontdoor import handle_message

    launched: list[list[str]] = []
    started_uris: list[str] = []

    class _FakeProc:
        pid = 4321

        def wait(self):
            return 0

    monkeypatch.setattr(subprocess, "Popen", lambda cmd: launched.append(cmd) or _FakeProc())
    monkeypatch.setattr(adt.shutil, "which", lambda name: f"C:\\Windows\\System32\\{name}" if name.endswith(".exe") else None)
    if hasattr(adt.os, "startfile"):
        monkeypatch.setattr(adt.os, "startfile", lambda uri: started_uris.append(uri))

    monkeypatch.setattr(
        adt.WindowManager,
        "list_windows",
        lambda self, title_filter=None, limit=50: {"success": True, "windows": [{"title": "Untitled - Notepad"}]},
    )
    monkeypatch.setattr(
        adt.WindowManager,
        "focus_window",
        lambda self, title=None, window_title=None: {"success": True, "title": title},
    )
    monkeypatch.setattr(
        adt.WindowManager,
        "minimize_window",
        lambda self, title=None: {"success": True, "title": title},
    )

    hub = _hub(tmp_path)
    r_calc = handle_message("open calculator", "cli", "local", hub=hub)
    assert r_calc["status"] == "completed"
    assert "calc.exe" in r_calc["answer"]
    assert launched and "calc.exe" in launched[0][0]

    r_list = handle_message("list open windows", "cli", "local", hub=hub)
    assert r_list["status"] == "completed"
    assert "Untitled - Notepad" in r_list["answer"]

    r_focus = handle_message("switch to Notepad", "cli", "local", hub=hub)
    assert r_focus["status"] == "completed"
    assert "Focused window: Notepad" in r_focus["answer"]

    r_min = handle_message("minimize Notepad", "cli", "local", hub=hub)
    assert r_min["status"] == "completed"
    assert "Minimized window: Notepad" in r_min["answer"]

    if hasattr(adt.os, "startfile"):
        uri_res = adt.ApplicationLauncher().launch_application("settings")
        assert uri_res["success"] is True
        assert started_uris == ["ms-settings:"]


def test_clients_clarify_handles_pasted_portfolio_without_orchestrator_or_web_search(tmp_path):
    from core.frontdoor import handle_message

    spy = _ChatSpyLLM()
    hub = _hub(tmp_path, llm=spy)

    first = handle_message("hey can you find me clients for my freelance", "cli", "local", hub=hub)
    assert first["intent"] == "CLARIFY"

    pasted = "Experience\nProgrammer Analyst Trainee — Cognizant\nFreelance Web Projects: WordPress, Shopify, Python, FastAPI"
    reply = handle_message(pasted, "cli", "local", hub=hub)
    assert reply["intent"] == "CHAT"
    assert reply["status"] == "completed"
    assert len(spy.calls) == 1

    # Confirming the niche afterward still runs the client strategy search
    def fake_search(q: str, limit: int = 8):
        return {"results": [{"title": "Edu Consultancy", "url": "https://example.com", "snippet": "Hyderabad"}]}

    third = handle_message("WordPress and AI assistants for education consultancies in Hyderabad", "cli", "local", hub=hub, web_search_fn=fake_search)
    assert third["strategy"] == "clients"


def test_clients_clarify_memory_pushback_never_loops(tmp_path):
    from core.frontdoor import handle_message

    hub = _hub(tmp_path, llm=_ChatSpyLLM())
    first = handle_message(
        "hey i am looking to find clients for my freelance can you find 10 clients that could potentially convert",
        "cli",
        "local",
        hub=hub,
    )
    assert first["intent"] == "CLARIFY"

    def fake_search(q: str, limit: int = 8):
        return {"results": [{"title": "Local Consultancy", "url": "https://example.org", "snippet": "Hyderabad"}]}

    second = handle_message("you already know what i offer right", "cli", "local", hub=hub, web_search_fn=fake_search)
    assert second["intent"] == "QUESTION"
    assert second["strategy"] == "clients"
    assert "Using what I have saved" in second["answer"]


def test_explicit_client_batch_research_routes_to_task_not_clarify(tmp_path):
    from core.frontdoor import _plan_web_strategy, handle_message

    prompt = "i need clients, prepare a batch of list 10 to send proposals, research on the web to find potential clients for me"
    assert _plan_web_strategy(prompt, tmp_path) is None

    called = []

    def fake_task(**kwargs):
        called.append(kwargs.get("text"))
        return {"status": "completed", "answer": "Prepared 10 prospects."}

    hub = _hub(tmp_path, llm=_ChatSpyLLM())
    res = handle_message(prompt, "cli", "local", hub=hub, task_handler=fake_task)
    assert res["intent"] != "CLARIFY"
    assert res["status"] == "completed"


def test_live_connected_service_queries_route_to_task_not_question():
    from core.router import AraniRouter

    router = AraniRouter()
    for prompt in (
        "summarize my leads from notion",
        "how many clients do i have in notion as leads",
        "show my CRM pipeline",
        "list my upcoming bills and renewals",
        "sync all my connections",
        "check my unread emails",
    ):
        assert router.classify(prompt)["intent"] == "TASK", f"Expected TASK for: {prompt}"
    # Explanatory questions stay non-task
    assert router.classify("how do i use notion")["intent"] != "TASK"


def test_weather_query_uses_saved_city_and_open_meteo_fallback(monkeypatch):
    import core.frontdoor as fd

    monkeypatch.setattr(fd, "_saved_user_city", lambda root=None: "Hyderabad")
    monkeypatch.setattr(fd, "_fetch_live_weather", lambda city: {
        "status": "completed",
        "source_label": "Open-Meteo live forecast",
        "answer": f"7-Day Weather Forecast — {city}\n- 2026-12-19: 18°C – 29°C, rain chance 5%",
        "sources": [{"index": 1, "title": f"Open-Meteo forecast ({city})", "url": "https://open-meteo.com/", "snippet": "18-29C"}],
    })
    res = fd.run_fast_web_search("fetch this weeks weather report")
    assert res["status"] == "completed"
    assert "Hyderabad" in res["answer"]
    assert res["sources"]


def test_timer_delivery_is_literal_once_after_restart(tmp_path, monkeypatch):
    from datetime import timedelta
    from core.scheduler.engine import SchedulerEngine

    spy = _ChatSpyLLM()
    now = datetime(2030, 1, 1, 15, 10, tzinfo=timezone.utc)
    hub = _hub(tmp_path, llm=spy)
    messages = []
    monkeypatch.setattr("integrations.channels.daemon.deliver_cron_result",
                        lambda *args, **kwargs: messages.append(args))
    for text in ("set a timer for 10 minutes", "10 minute ka timer lagao",
                 "remind me to go to bed at 7", "remind me at 3:20 pm to delete files"):
        reply = handle_message(text, "telegram", 1001, hub=hub, now=now)
        assert reply["lane"] == 4 and reply["status"] == "completed"
        assert "defaulted" not in reply["answer"]
    assert not spy.calls
    store = SchedulerStore(tmp_path / "data" / "arani_scheduler.db")
    calls = []
    engine = SchedulerEngine(store, calls.append, clock=lambda: now)
    assert not engine.run_pending()
    now += timedelta(minutes=10)
    assert len(engine.run_pending()) == 3
    assert not engine.run_pending()
    assert ("telegram", "1001", "Reminder: delete files") in messages
    assert len(messages) == 3
    now = now.replace(hour=19, minute=0)
    assert len(engine.run_pending()) == 1
    assert messages[-1] == ("telegram", "1001", "Reminder: go to bed")
    assert not calls


def test_bad_reminder_times_do_not_save(tmp_path):
    hub = _hub(tmp_path)
    now = datetime(2030, 1, 1, 15, 10, tzinfo=timezone.utc)
    for text in ("remind me to send a message", "start a 0 second timer", "remind me today at 1 pm to eat",
                 "remind me tomorrow at 13 pm to eat", "remind me at 25:00 to eat"):
        reply = handle_message(text, "telegram", 1001, hub=hub, now=now)
        assert reply["status"] == "needs_review"
    assert not SchedulerStore(tmp_path / "data" / "arani_scheduler.db").list_jobs()


def test_timer_controls_scope_and_ambiguity(tmp_path):
    hub = _hub(tmp_path)
    def ask(text, user=1, channel="telegram"):
        return handle_message(text, channel, user, hub=hub)["answer"]

    ask("start a 2 minute timer")
    ask("start a 5 minute timer")
    ask("remind me in 1 hour to stretch")
    listed = ask("list my timers")
    assert "stretch" not in listed and "2 minute" in listed
    assert "stretch" in ask("what reminders do I have?")
    assert "No matching" in ask("show timers", 2)
    assert "No matching" in ask("show timers", channel="cli")
    assert "choose one" in ask("cancel the timer")
    key = listed.splitlines()[1].split()[0]
    assert "No matching" in ask("cancel timer " + key, 2)
    assert "Cancelled" in ask("cancel timer " + key)
    assert "2 minute" not in ask("list timers")
    assert "Cancelled" in ask("cancel my timer")
    assert "stretch" in ask("list reminders")


def test_runtime_reads_chat_reminders_and_records_blocked_delivery(tmp_path, monkeypatch):
    from datetime import timedelta
    from core.scheduler.runtime import create_scheduler
    from integrations.channels.adapters import OutboundMessage

    now = datetime(2030, 1, 1, 15, 10, tzinfo=timezone.utc)
    (tmp_path / "config.yaml").write_text("security:\n  allow_network: false\n")
    handle_message("start a 30 second timer", "telegram", 1, hub=_hub(tmp_path), now=now)
    worker = create_scheduler(tmp_path)
    worker.engine.clock = lambda: now + timedelta(minutes=2)

    def blocked(channel, target, message, *, allow_network):
        assert not allow_network
        assert message.startswith("Late reminder")
        return OutboundMessage(channel, target, message, False, "offline")

    monkeypatch.setattr("integrations.channels.daemon.deliver_cron_result", blocked)
    outcome, = worker.engine.run_pending()
    assert outcome["delivery_error"] == "offline"
    assert worker.engine.store.list_execution_history()[0]["delivery_error"] == "offline"
    assert not worker.engine.run_pending()


def test_recurring_chat_reminder_waits_one_interval(tmp_path):
    now = datetime(2030, 1, 1, 15, 10, tzinfo=timezone.utc)
    answer = handle_message("remind me every 15 minutes to stretch", "cli", "local",
                            hub=_hub(tmp_path), now=now)
    assert "15:25" in answer["answer"] and "Every 15" in answer["answer"]
    job, = SchedulerStore(tmp_path / "data" / "arani_scheduler.db").list_jobs()
    assert job.next_run == now.replace(minute=25).isoformat()


def test_local_routine_clock_and_undo_by_owner(tmp_path):
    from datetime import timedelta
    from core.scheduler.engine import SchedulerEngine

    hub = _hub(tmp_path)
    now = datetime(2030, 1, 4, 8, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    def ask(text, user=1):
        return handle_message(text, "cli", user, hub=hub, now=now)
    assert ask("remind me weekdays at 9 am to stretch")["status"] == "completed"
    store = SchedulerStore(tmp_path / "data" / "arani_scheduler.db")
    now = now.replace(hour=9)
    assert SchedulerEngine(store, lambda job: None, clock=lambda: now).run_pending()
    assert datetime.fromisoformat(store.list_jobs()[0].next_run) == now + timedelta(days=3)
    ask("start a 2 minute timer")
    ask("start a 5 minute timer")
    assert ask("undo last timer", 2)["status"] == "needs_review"
    assert ask("undo last timer")["status"] == "completed"
    assert [job.task for job in store.pending_reminders("cli", "1", timers_only=True)] == ["2 minute timer finished"]
