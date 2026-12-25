"""Focused tests for Telegram access control, group filtering, callback owner check, and cron delivery guard."""

from __future__ import annotations

import json
import pytest

from core.gateway import AraniGatewayHub
from integrations.channels.daemon import ChannelDaemonManager, TelegramDaemon, deliver_cron_result


def _fake_urlopen(monkeypatch, updates: list[dict]):
    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"ok": True, "result": updates}).encode("utf-8")

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: _Resp())


def test_unauthorized_user_ignored_with_no_handler_or_reply(monkeypatch):
    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.delenv("ARANI_TELEGRAM_ALLOWED_CHAT_IDS", raising=False)
    calls = []
    daemon = TelegramDaemon(
        handler=lambda ch, cid, txt: calls.append((ch, cid, txt)),
        config={"channels": {"telegram": {"allowed_user_ids": [1001]}}},
    )
    _fake_urlopen(monkeypatch, [
        {"update_id": 1, "message": {"chat": {"id": 9999}, "from": {"id": 9999}, "text": "hi"}}
    ])
    daemon._poll_once()
    assert calls == []


def test_empty_allowed_user_ids_does_not_start_and_ignores_all(monkeypatch):
    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.delenv("ARANI_DISCORD_BOT_TOKEN", raising=False)
    monkeypatch.delenv("ARANI_SLACK_BOT_TOKEN", raising=False)
    monkeypatch.setattr("integrations.channels.daemon._BaseDaemon.start", lambda self: None)

    mgr = ChannelDaemonManager(config={"channels": {"telegram": {"allowed_user_ids": []}}})
    assert mgr.start_all() == []

    calls = []
    daemon = TelegramDaemon(
        handler=lambda ch, cid, txt: calls.append((ch, cid, txt)),
        config={"channels": {"telegram": {"allowed_user_ids": []}}},
    )
    _fake_urlopen(monkeypatch, [
        {"update_id": 1, "message": {"chat": {"id": 1001}, "from": {"id": 1001}, "text": "hi"}}
    ])
    daemon._poll_once()
    assert calls == []


def test_approval_button_pressed_by_non_owner_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tok")
    calls = []
    daemon = TelegramDaemon(
        handler=lambda ch, cid, txt: calls.append((ch, cid, txt)),
        config={"channels": {"telegram": {"allowed_user_ids": [1001, 2002]}}},
    )
    _fake_urlopen(monkeypatch, [
        {"update_id": 1, "callback_query": {"from": {"id": 2002}, "message": {"chat": {"id": 2002}}, "data": "approve:apr-1"}},
        {"update_id": 2, "callback_query": {"from": {"id": 1001}, "message": {"chat": {"id": 1001}}, "data": "approve:apr-1"}},
    ])
    daemon._poll_once()
    daemon._poll_once()
    assert calls == [("telegram_callback", "1001", "approve:apr-1")]

    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={"model": {"chat_model": "d", "task_model": "d", "name": "d"}, "channels": {"telegram": {"allowed_user_ids": [1001, 2002]}}},
    )
    assert hub.handle_approval_callback(2002, "approve:apr-1")["accepted"] is False
    assert not hub.handle_approval_callback(1001, "approve:apr-1")["accepted"]


def test_group_chat_accepts_allowed_user_and_rejects_other_in_same_group(monkeypatch):
    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tok")
    monkeypatch.delenv("ARANI_TELEGRAM_ALLOWED_CHAT_IDS", raising=False)
    calls = []
    daemon = TelegramDaemon(
        handler=lambda ch, cid, txt: calls.append((ch, cid, txt)),
        config={"channels": {"telegram": {"allowed_user_ids": [1001]}}},
    )
    _fake_urlopen(monkeypatch, [
        {"update_id": 1, "message": {"chat": {"id": -100555, "type": "group"}, "from": {"id": 1001}, "text": "allowed msg"}},
        {"update_id": 2, "message": {"chat": {"id": -100555, "type": "group"}, "from": {"id": 7777}, "text": "blocked msg"}},
    ])
    daemon._poll_once()
    assert calls == [("telegram", "-100555", "allowed msg")]


def test_deliver_cron_result_refuses_unauthorized_telegram_chat_id(monkeypatch):
    monkeypatch.delenv("ARANI_TELEGRAM_ALLOWED_CHAT_IDS", raising=False)
    monkeypatch.delenv("ARANI_TELEGRAM_CHAT_ID", raising=False)
    with pytest.raises(PermissionError):
        deliver_cron_result(
            "telegram",
            "9999",
            "cron output",
            allow_network=False,
            config={"channels": {"telegram": {"allowed_user_ids": [1001]}}},
        )


def test_channel_task_blocks_desktop_shell_and_script_cron(tmp_path):
    hub = AraniGatewayHub(
        arani_root=tmp_path,
        config={"model": {"chat_model": "d", "task_model": "d", "name": "d"}, "channels": {"telegram": {"allowed_user_ids": [1001]}}},
    )
    for prompt in (
        "Take a desktop screenshot",
        "Run a shell command to check uptime",
        "Schedule a cron script payload",
    ):
        res = hub.handle_request(prompt, mode="agent", channel="telegram", conversation_id="telegram:1001")
        assert res["status"] == "unsupported"
        assert "restricted mode" in res["answer"].lower()
