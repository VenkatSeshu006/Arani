"""Tests for Telegram chat allowlist, ProactiveHeartbeat daily brief, and /brief command."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from core.heartbeat import ProactiveHeartbeat
from integrations.channels.daemon import TelegramDaemon


def test_telegram_daemon_allowlist_blocks_unauthorized_chat(monkeypatch):
    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.setenv("ARANI_TELEGRAM_ALLOWED_CHAT_IDS", "111,222")
    handled = []
    daemon = TelegramDaemon(handler=lambda ch, cid, txt: handled.append((ch, cid, txt)))
    assert daemon._is_chat_allowed("111") is True
    assert daemon._is_chat_allowed("999") is False


def test_proactive_heartbeat_collects_signals_and_notifies(tmp_path):
    ws = tmp_path / "workspace" / "projects"
    ws.mkdir(parents=True)
    (ws / "leads.md").write_text("- [ ] Follow up with ABC Constructions\n- [x] Done item\n", encoding="utf-8")

    notified = []
    hb = ProactiveHeartbeat(tmp_path, workspace_root=ws, notify_fn=notified.append)
    brief = hb.tick()
    assert brief is not None
    assert "ABC Constructions" in brief
    assert hb.tick() is None
    assert len(notified) == 1

    # When nothing actionable, tick() does not notify unless force=True
    (ws / "leads.md").write_text("- [x] Done item\n", encoding="utf-8")
    assert hb.tick() is None
    assert hb.tick(force=True) is not None


def test_brief_slash_command(tmp_path, monkeypatch):
    import arani

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    mr = SimpleNamespace(get_model_info=lambda: {})
    assert arani._handle_slash_command("/brief", mr, [], None, tmp_path) is True
    assert "Arani Daily Brief" in "\n".join(str(x) for x in printed)


def test_connect_telegram_guide_and_nl_match(tmp_path, monkeypatch):
    import arani
    from core.env_setup import SERVICE_GUIDES, SUPPORTED_SERVICES

    assert "ARANI_TELEGRAM_BOT_TOKEN" in SUPPORTED_SERVICES["telegram"]
    assert "ARANI_TELEGRAM_ALLOWED_CHAT_IDS" in SERVICE_GUIDES["telegram"]
    assert "@BotFather" in SERVICE_GUIDES["telegram"]

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    monkeypatch.setattr(arani.Prompt, "ask", lambda *a, **kw: "")
    mr = SimpleNamespace(get_model_info=lambda: {})
    assert arani._handle_slash_command("/connect telegram", mr, [], None, tmp_path) is True
    assert "@BotFather" in "\n".join(str(x) for x in printed)


def test_resolve_nl_slash_intent():
    import arani

    assert arani._resolve_nl_slash_intent("let's connect to my telegram bot now") == "/connect telegram"
    assert arani._resolve_nl_slash_intent("give me my daily brief") == "/brief"
    assert arani._resolve_nl_slash_intent("turn on cloud mode") == "/cloud on"
    assert arani._resolve_nl_slash_intent("switch to local") == "/cloud off"
    assert arani._resolve_nl_slash_intent("show available models") == "/models"
    assert arani._resolve_nl_slash_intent("what skills do you have") == "/skills"
    assert arani._resolve_nl_slash_intent("show harness lessons") == "/harness"
    assert arani._resolve_nl_slash_intent("how do I connect telegram?") is None
    assert arani._resolve_nl_slash_intent("Don't connect Gmail") is None
    assert arani._resolve_nl_slash_intent("Check the code that connects Telegram") is None
    assert arani._resolve_nl_slash_intent("Connect Gmail and write a setup guide") is None
    assert arani._resolve_nl_slash_intent("write a python function fibonacci") is None
    assert arani._resolve_nl_slash_intent("Alright how is my telegram bot doing") == "/status telegram"


def test_status_telegram_command_and_router(tmp_path, monkeypatch):
    import arani
    from core.router import AraniRouter

    class BoomLLM:
        def generate(self, **kw):
            raise AssertionError("LLM should not be called")

    assert AraniRouter(llm=BoomLLM()).classify("Alright how is my telegram bot doing")["intent"] == "QUESTION"

    printed = []
    monkeypatch.setattr(arani.console, "print", lambda obj, *a, **kw: printed.append(getattr(obj, "renderable", str(obj))))
    monkeypatch.delenv("ARANI_TELEGRAM_BOT_TOKEN", raising=False)
    mr = SimpleNamespace(get_model_info=lambda: {})
    assert arani._handle_slash_command("/status telegram", mr, [], None, tmp_path) is True
    out = "\n".join(str(x) for x in printed)
    assert "Token configured:" in out
    assert "python arani.py --daemon" in out


def test_daemon_channel_handler_calls_handle_request_and_replies(monkeypatch):
    import arani
    import integrations.channels.adapters as adapters_mod

    sent = []

    class FakeHub:
        config = {"security": {"allow_network": True}}

        def handle_request(self, text, mode="auto", conversation_id=None):
            return {"intent": "CHAT", "status": "completed", "answer": f"Reply to: {text} ({conversation_id})"}

    class FakeTG:
        def __init__(self, allow_network=False):
            self.allow_network = allow_network

        def send_message(self, chat_id, text):
            sent.append((self.allow_network, chat_id, text))
            return {"success": True}

    monkeypatch.setattr(adapters_mod, "TelegramChannelAdapter", FakeTG)
    res = arani._handle_daemon_channel_message(FakeHub(), "telegram", "98765", "summarize my notes")
    assert res["status"] == "completed"
    assert sent == [(True, "98765", "Reply to: summarize my notes (telegram:98765)")]


def test_main_daemon_initializes_without_name_error(monkeypatch, tmp_path):
    import sys
    import types
    import arani
    import core.gateway as gateway_mod
    import integrations.channels.daemon as daemon_mod

    env_loaded = []
    uvicorn_calls = []

    class FakeHub:
        pass

    class FakeDM:
        def __init__(self, handler):
            self.handler = handler

        def start_all(self):
            return ["TelegramDaemon"]

    monkeypatch.setattr(arani, "load_local_env", lambda root: env_loaded.append(root) or {})
    monkeypatch.setattr(arani.console, "print", lambda *a, **kw: None)
    monkeypatch.setattr(gateway_mod, "AraniGatewayHub", FakeHub)
    monkeypatch.setattr(daemon_mod, "ChannelDaemonManager", FakeDM)
    monkeypatch.setitem(sys.modules, "uvicorn", types.SimpleNamespace(run=lambda *a, **kw: uvicorn_calls.append((a, kw))))
    monkeypatch.setitem(sys.modules, "api.app", types.SimpleNamespace(app=object()))
    monkeypatch.setattr(sys, "argv", ["arani.py", "--daemon"])

    arani.main()
    assert len(env_loaded) == 1
    assert env_loaded[0] == Path(arani.__file__).resolve().parent
    assert len(uvicorn_calls) == 1


def test_quiet_hours_and_delivery_notice(tmp_path, monkeypatch):
    from datetime import datetime
    from core.scheduler.models import ScheduledJob
    from core.scheduler.store import SchedulerStore
    from core.scheduler.engine import SchedulerEngine
    from datetime import timezone
    import core.heartbeat as module

    now = datetime.now(timezone.utc)
    store = SchedulerStore(tmp_path / "data" / "arani_scheduler.db")
    job = ScheduledJob(name="private", task="private", run_at=now.isoformat(),
                       metadata={"payload_type": "reminder", "delivery_channel": "unknown", "delivery_target": "1"})
    store.save_job(job)
    SchedulerEngine(store, lambda j: None).run_pending()
    hb = ProactiveHeartbeat(tmp_path, config={"briefing": {"quiet_hours": "22:00-07:00"}})
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else datetime(2030, 1, 1, 23)
    monkeypatch.setattr(module, "datetime", Clock)
    assert hb.tick() is None
    hb.config["briefing"]["quiet_hours"] = "invalid"
    assert hb.tick() is None
    brief = hb.tick(force=True)
    assert "delivery failed" in brief and "private" not in brief
