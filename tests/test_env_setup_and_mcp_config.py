"""Verification tests for local `.env` setup, `config.yaml` MCP wiring, and `prompt_toolkit` session."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from core.env_setup import (
    SUPPORTED_SERVICES,
    load_local_env,
    save_env_var,
    service_status,
)
from integrations.mcp.config import MCPServerConfig
from integrations.mcp.runtime import create_mcp_manager


ARANI_ROOT = Path(__file__).resolve().parents[1]


def test_load_local_env_parses_and_preserves_existing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    monkeypatch.setattr(os, "environ", os.environ.copy())
    os.environ.pop("ARANI_TELEGRAM_BOT_TOKEN", None)
    os.environ["ARANI_SLACK_BOT_TOKEN"] = "existing-slack-token"

    (tmp_path / ".env").write_text(
        "# comment line\n"
        "\n"
        'ARANI_TELEGRAM_BOT_TOKEN="tg-secret-123"\n'
        "export ARANI_SLACK_BOT_TOKEN=new-should-not-override\n"
        "ARANI_SMTP_HOST='smtp.example.com'\n",
        encoding="utf-8",
    )
    os.environ.pop("ARANI_SMTP_HOST", None)

    loaded = load_local_env(tmp_path)

    assert loaded == 3

    assert os.environ["ARANI_TELEGRAM_BOT_TOKEN"] == "tg-secret-123"
    assert os.environ["ARANI_SLACK_BOT_TOKEN"] == "existing-slack-token"
    assert os.environ["ARANI_SMTP_HOST"] == "smtp.example.com"


def test_save_env_var_allows_supported_and_rejects_arbitrary_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ARANI_TELEGRAM_BOT_TOKEN", raising=False)

    save_env_var(tmp_path, "ARANI_TELEGRAM_BOT_TOKEN", "123456:ABC-DEF")

    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "ARANI_TELEGRAM_BOT_TOKEN=123456:ABC-DEF" in env_text

    for bad_key in ("PATH", "MALICIOUS_VAR", "", "   "):
        with pytest.raises(ValueError, match="Unsupported environment variable"):
            save_env_var(tmp_path, bad_key, "anything")

    with pytest.raises(ValueError, match="single-line"):
        save_env_var(tmp_path, "ARANI_TELEGRAM_BOT_TOKEN", "line1\nEVIL=1")


def test_service_status_reports_booleans_without_leaking_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for keys in SUPPORTED_SERVICES.values():
        for key in keys:
            monkeypatch.delenv(key, raising=False)

    secret = "super-secret-telegram-token-value"
    save_env_var(tmp_path, "ARANI_TELEGRAM_BOT_TOKEN", secret)

    status = service_status()

    assert status["telegram"] is True
    assert status["discord"] is False
    assert all(isinstance(v, bool) for v in status.values())
    assert secret not in repr(status)


def test_config_yaml_mcp_servers_parse_and_disabled_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARANI_ZAPIER_MCP_TOKEN", raising=False)
    monkeypatch.delenv("ARANI_CLOUDFLARE_API_TOKEN", raising=False)
    config_path = ARANI_ROOT / "config.yaml"
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    mcp_section = raw.get("mcp", {})
    servers = mcp_section.get("servers", [])

    parsed = [MCPServerConfig.from_dict(entry) for entry in servers]
    names = [cfg.name for cfg in parsed]

    assert "arani_filesystem" in names
    assert "arani_remote_http" in names
    assert "zapier" in names
    assert create_mcp_manager(config_path=config_path) is None


def test_prompt_toolkit_session_with_word_completer(monkeypatch: pytest.MonkeyPatch) -> None:
    from prompt_toolkit import PromptSession
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.completion import Completer
    from prompt_toolkit.document import Document
    from prompt_toolkit.input import DummyInput
    from prompt_toolkit.output import DummyOutput

    import arani

    monkeypatch.setattr(arani, "_PROMPT_SESSION", None)

    with create_app_session(input=DummyInput(), output=DummyOutput()):
        session = arani._get_prompt_session()

    assert isinstance(session, PromptSession)
    assert isinstance(session.completer, Completer)
    assert "/connect" in session.completer.words
    assert list(session.completer.get_completions(Document("okay, I"), None)) == []
    assert any(c.text == "/connect" for c in session.completer.get_completions(Document("/con"), None))


def test_smtp_email_send_fail_closed_and_direct_transport(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import smtplib
    from integrations.channels.adapters import EmailChannelAdapter, send_smtp_email
    from tools.arani_tools import build_registry

    monkeypatch.setenv("ARANI_SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("ARANI_SMTP_PORT", "587")
    monkeypatch.setenv("ARANI_SMTP_USER", "sender@gmail.com")
    monkeypatch.setenv("ARANI_SMTP_PASSWORD", "app-pass-1234")

    # Fail-closed when allow_network=False
    blocked = send_smtp_email("dest@example.com", "Hi", "Body", allow_network=False)
    assert blocked["ok"] is False
    assert "allow_network=false" in blocked["error"]

    # Header injection rejected
    with pytest.raises(ValueError, match="newline"):
        send_smtp_email("dest@example.com\r\nBcc: evil@example.com", "Hi", "Body", allow_network=True)

    # Real smtplib flow (mocked SMTP socket) with workspace attachment
    (tmp_path / "note.txt").write_text("hello attachment", encoding="utf-8")
    sent_messages: list[object] = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=20):
            self.host = host
            self.port = port
            self.tls_started = False
            self.logged_in = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            pass

        def starttls(self, context=None):
            self.tls_started = True

        def login(self, user, password):
            self.logged_in = (user, password)

        def send_message(self, msg):
            sent_messages.append((self.host, self.port, self.tls_started, self.logged_in, msg))

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)

    res = send_smtp_email(
        to="dest@example.com",
        subject="Arani Test",
        body="Hello from Arani",
        allow_network=True,
        attachments=["note.txt"],
        workspace_root=tmp_path,
    )
    assert res["ok"] is True
    assert len(sent_messages) == 1
    host, port, tls_started, logged_in, msg = sent_messages[0]
    assert (host, port, tls_started) == ("smtp.gmail.com", 587, True)
    assert logged_in == ("sender@gmail.com", "app-pass-1234")
    assert msg["To"] == "dest@example.com"
    assert msg["Subject"] == "Arani Test"

    # EmailChannelAdapter.send_text uses real SMTP transport
    adapter = EmailChannelAdapter(allow_network=True)
    outbound = adapter.send_text("dest@example.com", "Adapter body")
    assert outbound.delivered is True
    assert len(sent_messages) == 2

    # email_send tool registered in ToolRegistry
    reg = build_registry(str(tmp_path), config={"security": {"allow_network": True}})
    tool_res = reg.execute("email_send", {"to": "dest@example.com", "subject": "Tool", "body": "Via tool"})
    assert tool_res["ok"] is True
    assert len(sent_messages) == 3


def test_universal_integration_onboarding_gmail_notion_and_unknown_web_lookup(tmp_path: Path) -> None:
    from core.env_setup import integration_setup_guide
    from core.frontdoor import handle_message

    def fake_search(query: str):
        return [
            {
                "title": "Airtable API & MCP Docs",
                "url": "https://airtable.com/developers/web/api/introduction",
                "snippet": "Create a personal access token in Airtable Builder Hub.",
            }
        ]

    # Direct integration_setup_guide checks
    gmail = integration_setup_guide("gmail")
    assert "/connect imap" in gmail["answer"]
    assert "/connect smtp" in gmail["answer"]

    notion = integration_setup_guide("notion")
    assert "/connect notion" in notion["answer"]
    assert "NOTION_API_KEY" in notion["answer"]

    airtable = integration_setup_guide("airtable", web_search_fn=fake_search)
    assert airtable["known"] is False
    assert "https://airtable.com/developers/web/api/introduction" in airtable["answer"]
    assert "/connect zapier" in airtable["answer"]

    # Frontdoor routing checks for natural language prompts
    class _DummyHub:
        def __init__(self, root: Path):
            self.arani_root = root
            self.config = {"security": {"allow_network": False}, "agent": {"runtime": "pi"}}
            self.memory = None

    hub = _DummyHub(tmp_path)
    r_gmail = handle_message("add gmail", "cli", "local", hub=hub)
    assert r_gmail["status"] == "completed"
    assert "/connect imap" in r_gmail["answer"] and "/connect smtp" in r_gmail["answer"]

    r_notion = handle_message("give it notion access", "cli", "local", hub=hub)
    assert r_notion["status"] == "completed"
    assert "/connect notion" in r_notion["answer"]

    r_airtable = handle_message("connect airtable to arani", "cli", "local", hub=hub, web_search_fn=fake_search)
    assert r_airtable["status"] == "completed"
    assert "https://airtable.com/developers/web/api/introduction" in r_airtable["answer"]


def test_muse_connector_catalog_guided_setup_and_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import os
    from fastapi.testclient import TestClient
    import api.app as app_mod
    from core.env_setup import CONNECTOR_CATALOG, connector_catalog_status, integration_setup_guide

    monkeypatch.setattr(os, "environ", os.environ.copy())

    categories = {c["category"] for c in CONNECTOR_CATALOG}
    assert {"Featured", "Productivity", "Social & Entertainment", "Health & Fitness", "Business", "Travel", "Food", "Errands"}.issubset(categories)

    zomato = integration_setup_guide("zomato")
    assert zomato["known"] is True
    assert zomato["connect_url"] == "https://www.zomato.com/"
    assert "/connect zapier" in zomato["answer"]

    swiggy = integration_setup_guide("swiggy")
    assert swiggy["connect_url"] == "https://www.swiggy.com/"

    drive = integration_setup_guide("google drive")
    assert "https://mcp.zapier.com/" in drive["answer"]

    with TestClient(app_mod.app, base_url="http://127.0.0.1:8765") as client:
        monkeypatch.setattr(app_mod.gateway, "arani_root", tmp_path)
        cat = client.get("/api/v1/integrations/catalog")
        assert cat.status_code == 200
        ids = {c["id"] for c in cat.json()["connectors"]}
        assert {"gmail", "zomato", "swiggy", "eight-sleep", "uber-parcel", "opentable", "meta"}.issubset(ids)

        bad = client.post("/api/v1/integrations/connect", json={"env_vars": {"PATH": "evil"}})
        assert bad.status_code == 400

        ok = client.post("/api/v1/integrations/connect", json={"env_vars": {"STRIPE_API_KEY": "sk_test_123"}})
        assert ok.status_code == 200
        assert ok.json()["saved_keys"] == ["STRIPE_API_KEY"]
        stripe_row = next(c for c in connector_catalog_status() if c["id"] == "stripe")
        assert stripe_row["configured"] is True
