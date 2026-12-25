"""Tests for channel startup gating, Telegram user allowlist, restricted mode, and global inference lock."""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path
import threading
import yaml

import core.gateway as gateway_mod
from core.gateway import AraniGatewayHub
from integrations.channels.adapters import ChannelRegistry, TelegramChannelAdapter
from integrations.channels.daemon import ChannelDaemonManager, TelegramDaemon


class _DummyLLM:
    model_id = "dummy-local"

    def generate(self, **kwargs):
        return "ok"


def _make_hub(tmp_path: Path, extra_cfg: dict | None = None, orch_factory=None) -> AraniGatewayHub:
    cfg = {
        "model": {"chat_model": "dummy", "task_model": "dummy", "name": "dummy"},
        "security": {"allow_network": True, "allow_workspace_only": True},
        "channels": {"telegram": {"allowed_user_ids": [1001]}},
    }
    if extra_cfg:
        cfg.update(extra_cfg)
    return AraniGatewayHub(
        arani_root=tmp_path,
        config=cfg,
        llm_factory=lambda **kw: _DummyLLM(),
        orchestrator_factory=orch_factory,
    )


def test_config_yaml_has_telegram_allowed_user_ids():
    cfg = yaml.safe_load(Path("config.yaml").read_text(encoding="utf-8"))
    ids = cfg["channels"]["telegram"]["allowed_user_ids"]
    assert isinstance(ids, list)


def test_start_all_only_starts_configured_channels_and_logs(monkeypatch, caplog):
    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tg-tok")
    monkeypatch.delenv("ARANI_DISCORD_BOT_TOKEN", raising=False)
    monkeypatch.delenv("ARANI_SLACK_BOT_TOKEN", raising=False)
    monkeypatch.setattr("integrations.channels.daemon._BaseDaemon.start", lambda self: None)

    caplog.set_level(logging.INFO, logger="integrations.channels.daemon")
    # Empty allowed_user_ids -> Telegram must NOT start
    mgr_empty = ChannelDaemonManager(config={"channels": {"telegram": {"allowed_user_ids": []}}})
    assert mgr_empty.start_all() == []

    # Non-empty allowed_user_ids + token -> only Telegram starts and is logged
    mgr = ChannelDaemonManager(config={"channels": {"telegram": {"allowed_user_ids": [42]}}})
    started = mgr.start_all()
    assert started == ["TelegramDaemon"]
    assert "Channel daemons started: TelegramDaemon" in caplog.text


def test_telegram_ignores_unauthorized_user_and_logs_id_time_only(monkeypatch, caplog):
    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tg-tok")
    handled = []
    daemon = TelegramDaemon(
        handler=lambda ch, cid, txt: handled.append((ch, cid, txt)),
        config={"channels": {"telegram": {"allowed_user_ids": [1001]}}},
    )

    payload = {
        "result": [
            {
                "update_id": 1,
                "message": {
                    "chat": {"id": 999},
                    "from": {"id": 8888},
                    "text": "TOP_SECRET_TEXT_SHOULD_NOT_LOG",
                },
            },
            {
                "update_id": 2,
                "message": {
                    "chat": {"id": 1001},
                    "from": {"id": 1001},
                    "text": "hello arani",
                },
            },
        ]
    }

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **kw: _FakeResp())
    caplog.set_level(logging.WARNING, logger="integrations.channels.daemon")
    daemon._poll_once()

    assert handled == [("telegram", "1001", "hello arani")]
    assert "user_id=8888" in caplog.text
    assert "TOP_SECRET_TEXT_SHOULD_NOT_LOG" not in caplog.text


def test_webhook_ignores_unauthorized_telegram_user_with_no_reply(tmp_path, caplog):
    hub = _make_hub(tmp_path)
    sent = []
    reg = ChannelRegistry(allow_network=True)
    reg.adapters["telegram"] = TelegramChannelAdapter(
        allow_network=True,
        transport=lambda m, u, b: sent.append((m, u, b)),
    )
    caplog.set_level(logging.WARNING, logger="integrations.channels.adapters")
    res = reg.handle_webhook(
        "telegram",
        {"message": {"chat": {"id": 999}, "from": {"id": 7777}, "text": "SECRET_WEBHOOK_MSG"}},
        hub,
    )
    assert res["status"] == "ignored"
    assert sent == []
    assert "user_id=7777" in caplog.text
    assert "SECRET_WEBHOOK_MSG" not in caplog.text


def test_channel_tasks_run_in_restricted_mode_and_owner_only_approvals(tmp_path, monkeypatch):
    captured = []

    class _FakeOrch:
        def run(self, text, context=None, thread_id=None):
            captured.append(context or {})
            return {"status": "completed", "answer": "ok"}

    hub = _make_hub(tmp_path, orch_factory=_FakeOrch)
    for blocked_prompt in (
        "Take a desktop screenshot now",
        "Run a shell command to list processes",
        "Schedule a cron script payload to clean logs",
        "Write a file to C:\\Windows\\Temp\\x.txt",
    ):
        res = hub.handle_request(blocked_prompt, mode="agent", conversation_id="telegram:1001")
        assert res["status"] == "unsupported"
        assert "restricted mode" in res["answer"].lower()
    assert captured == []

    ok_res = hub.handle_request("Create hello.py in workspace", mode="agent", conversation_id="telegram:1001")
    assert ok_res["status"] == "completed"
    assert captured[0]["restricted_mode"] is True
    assert captured[0]["allow_workspace_only"] is True
    assert set(captured[0]["blocked_tool_categories"]) == {"desktop", "vision", "shell", "system", "cron_script"}

    monkeypatch.setenv("ARANI_TELEGRAM_BOT_TOKEN", "tg-tok")
    posted = []
    tg = TelegramChannelAdapter(allow_network=True, transport=lambda m, u, b: posted.append(b))
    tg_out = hub.route_approval_prompt("Approve write?", "apr-1", origin_channel="telegram", telegram_adapter=tg)
    assert tg_out["target"] == "telegram_owner"
    assert tg_out["owner_id"] == 1001
    assert posted[0]["chat_id"] == "1001"
    assert "inline_keyboard" in posted[0]["reply_markup"]
    button = posted[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    assert not hub.handle_approval_callback(2002, button)["accepted"]
    resolved = hub.handle_approval_callback(1001, button)
    assert resolved["approved"] and resolved["approval_id"] == "apr-1"
    assert not hub.handle_approval_callback(1001, button)["accepted"]

    hub.route_approval_prompt("Confirm?", "apr-3", origin_channel="telegram", telegram_adapter=tg)
    expired = posted[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    with monkeypatch.context() as clock:
        clock.setattr("core.gateway.time.monotonic", lambda: float("inf"))
        assert not hub.handle_approval_callback(1001, expired)["accepted"]

    console_out = hub.route_approval_prompt("Approve?", "apr-2", origin_channel="discord")
    assert console_out["target"] == "local_console"


def test_global_inference_lock_returns_busy_queued(tmp_path):
    entered = threading.Event()
    release = threading.Event()

    def _slow_chat(**kwargs):
        entered.set()
        release.wait(timeout=3.0)
        return "done"

    hub = _make_hub(tmp_path)
    results = {}

    def _run_first():
        results["first"] = hub.handle_request("hi", mode="chat", chat_handler=_slow_chat)

    t = threading.Thread(target=_run_first)
    t.start()
    assert entered.wait(timeout=2.0)

    second = hub.handle_request("hi again", mode="chat")
    assert second["status"] == "queued"
    assert "busy, queued" in second["answer"].lower()

    release.set()
    t.join(timeout=2.0)
    assert results["first"]["answer"] == "done"
    assert not gateway_mod._GLOBAL_INFERENCE_LOCK.locked()


def test_whatsapp_baileys_bridge_and_imessage_bridge(monkeypatch):
    from integrations.channels.adapters import IMessageChannelAdapter, WhatsAppChannelAdapter

    posted = []
    monkeypatch.delenv("ARANI_WHATSAPP_TOKEN", raising=False)
    monkeypatch.delenv("ARANI_WHATSAPP_PHONE_ID", raising=False)
    monkeypatch.setenv("ARANI_WHATSAPP_BRIDGE_URL", "http://127.0.0.1:3001")
    wa = WhatsAppChannelAdapter(allow_network=True, transport=lambda m, u, b: posted.append((m, u, b)))
    inbound = wa.parse_webhook({"from": "+15551234", "chat_id": "123@g.us", "text": "hi", "mentioned": True})
    assert inbound.is_group is True
    assert inbound.mentioned is True
    out = wa.send_message("123@g.us", "pong")
    assert out.delivered is True
    assert posted[-1] == ("POST", "http://127.0.0.1:3001/send", {"to": "123@g.us", "text": "pong"})

    monkeypatch.setenv("ARANI_IMESSAGE_BRIDGE_URL", "http://127.0.0.1:3002")
    im = IMessageChannelAdapter(allow_network=True, transport=lambda m, u, b: posted.append((m, u, b)))
    im_in = im.parse_webhook({"sender": "+15559999", "chatGuid": "iMessage;-;+15559999", "text": "hello"})
    assert im_in.sender_id == "+15559999"
    im_out = im.send_message("iMessage;-;+15559999", "hi back")
    assert im_out.delivered is True
    assert posted[-1] == ("POST", "http://127.0.0.1:3002/send", {"chat_id": "iMessage;-;+15559999", "text": "hi back"})


def test_dm_pairing_and_group_require_mention(tmp_path):
    hub = _make_hub(tmp_path)
    hub.config["channels"]["whatsapp"] = {"dm_policy": "pairing", "require_mention": True}
    sent = []

    class _FakeWA:
        name = "whatsapp"
        allow_network = True

        def parse_webhook(self, payload):
            from integrations.channels.adapters import WhatsAppChannelAdapter
            return WhatsAppChannelAdapter().parse_webhook(payload)

        def send_message(self, chat_id, text):
            from integrations.channels.adapters import OutboundMessage
            sent.append((chat_id, text))
            return OutboundMessage("whatsapp", chat_id, text, True)

    reg = ChannelRegistry(allow_network=True, pairing_store_path=tmp_path / "pairing.json")
    reg.adapters["whatsapp"] = _FakeWA()

    # Unknown DM sender receives a pairing code instead of reaching the agent
    res1 = reg.handle_webhook("whatsapp", {"from": "+15550001", "text": "hello"}, hub)
    assert res1["status"] == "pairing_required"
    code = res1["pairing_code"]
    assert code in sent[-1][1]

    # Approve pairing code -> next DM succeeds
    assert reg.pairing_store.approve_code(code) == ("whatsapp", "+15550001")
    res2 = reg.handle_webhook("whatsapp", {"from": "+15550001", "text": "hello"}, hub)
    assert res2["delivered"] is True

    # Group message without mention is ignored; with mention is processed
    res3 = reg.handle_webhook(
        "whatsapp",
        {"from": "+15550001", "chat_id": "grp@g.us", "text": "random chat", "mentioned": False},
        hub,
    )
    assert res3["status"] == "ignored"
    res4 = reg.handle_webhook(
        "whatsapp",
        {"from": "+15550001", "chat_id": "grp@g.us", "text": "@arani hello", "mentioned": True},
        hub,
    )
    assert res4["delivered"] is True


def test_per_session_docker_sandbox_policy_and_container(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from core.sandbox.docker_backend import SessionDockerSandbox, resolve_sandbox_policy

    # Main session stays on host; channel DM/group resolves to per-session Docker
    main_pol = resolve_sandbox_policy(origin_channel="cli", conversation_id="local")
    assert main_pol["mode"] == "host"
    assert main_pol["docker_isolated"] is False

    dm_pol = resolve_sandbox_policy(origin_channel="telegram", conversation_id="telegram:1001")
    assert dm_pol["mode"] == "docker"
    assert dm_pol["docker_isolated"] is True
    assert dm_pol["scope"] == "session"
    assert dm_pol["container_name"].startswith("arani-sbx-")

    # Gateway passes sandbox_policy into orchestrator context
    captured = []

    class _Orch:
        def run(self, text, context=None, thread_id=None):
            captured.append(context or {})
            return {"status": "completed", "answer": "ok"}

    hub = _make_hub(tmp_path, orch_factory=_Orch)
    hub.handle_request("Create hello.py in workspace", mode="agent", conversation_id="telegram:1001")
    assert captured[-1]["sandbox_policy"]["mode"] == "docker"
    assert captured[-1]["sandbox_policy"]["scope"] == "session"

    # SessionDockerSandbox runs hardened container (--cap-drop=ALL, --network=none, no-new-privileges)
    calls = []
    monkeypatch.setattr("shutil.which", lambda name: "docker" if name == "docker" else None)

    def _fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:2] == ["docker", "inspect"]:
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

    monkeypatch.setattr("subprocess.run", _fake_run)
    sbx = SessionDockerSandbox("telegram:1001")
    res = sbx.run("echo ok", workspace_path=str(tmp_path))
    assert res["returncode"] == 0
    run_cmd = next(c for c in calls if c[:3] == ["docker", "run", "-d"])
    assert "--network=none" in run_cmd
    assert "--cap-drop=ALL" in run_cmd
    assert "--security-opt=no-new-privileges" in run_cmd
    assert any(c[:2] == ["docker", "exec"] for c in calls)


def test_serverless_sandbox_backend_fail_closed_and_exec_hibernate(monkeypatch):
    from core.sandbox.docker_backend import ServerlessSandboxBackend

    monkeypatch.delenv("ARANI_SANDBOX_ENDPOINT", raising=False)
    monkeypatch.delenv("ARANI_SANDBOX_TOKEN", raising=False)
    unconfigured = ServerlessSandboxBackend(provider="daytona")
    assert unconfigured.is_available() is False
    fail_res = unconfigured.run("pytest")
    assert fail_res["returncode"] == 127

    calls = []

    def _transport(method, url, body):
        calls.append((method, url, body))
        if url.endswith("/exec"):
            return {"stdout": "passed", "stderr": "", "returncode": 0, "sandbox_id": "sbx-42"}
        return {"ok": True}

    daytona = ServerlessSandboxBackend(
        provider="daytona",
        endpoint="https://sandbox.example.local",
        token="tok-123",
        auto_hibernate_seconds=180,
        transport=_transport,
    )
    assert daytona.is_available() is True
    out = daytona.run("pytest -q", workspace_id="ws-1")
    assert out["returncode"] == 0 and out["sandbox_id"] == "sbx-42"
    assert calls[0][1] == "https://sandbox.example.local/exec"
    assert calls[0][2]["auto_hibernate_seconds"] == 180
    assert daytona.hibernate("sbx-42") == {"ok": True}


def test_heartbeat_channel_delivery_and_generic_webhook(tmp_path):
    from fastapi.testclient import TestClient
    from api.app import app
    from core.heartbeat import ProactiveHeartbeat

    hb = ProactiveHeartbeat(
        tmp_path,
        deliver_to={"channel": "telegram", "chat_id": "9999"},
        allow_network=False,
        config={"channels": {"telegram": {"allowed_user_ids": [1001]}}},
    )
    try:
        hb.tick(force=True)
        assert False, "Expected PermissionError for unauthorized Telegram chat_id"
    except PermissionError:
        pass

    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        resp = client.post("/api/v1/webhooks/github", json={"topic": "github.push", "repo": "arani"})
    assert resp.status_code == 200
    assert resp.json()["topic"] == "github.push"


def test_unpair_removes_saved_identity_and_pending_codes(tmp_path):
    from integrations.channels.adapters import ChannelPairingStore

    path = tmp_path / "pairing.json"
    store = ChannelPairingStore(path)
    assert store.approve_code(store.issue_code("phone", "a"))
    other = store.issue_code("phone", "b")
    pending = store.issue_code("phone", "a")
    assert store.unpair("phone", "a")
    assert not store.approve_code(pending)
    assert not ChannelPairingStore(path).is_paired("phone", "a")
    assert store.approve_code(other) == ("phone", "b")
