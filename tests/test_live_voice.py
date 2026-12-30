"""Unit tests for Gemini Live readiness status and fail-closed WebSocket bridge."""

from __future__ import annotations

from fastapi.testclient import TestClient

import api.app as api_app
from tools.live_session import DEFAULT_LIVE_MODEL, DEFAULT_LIVE_VOICE, LIVE_IN_RATE, LIVE_OUT_RATE, live_voice_status


def test_live_voice_status_fails_closed_without_network(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-secret-key")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    status = live_voice_status({"security": {"allow_network": False}})
    assert status["available"] is False
    assert status["allow_network"] is False
    assert status["has_key"] is True
    assert status["model"] == DEFAULT_LIVE_MODEL
    assert status["voice"] == DEFAULT_LIVE_VOICE
    assert status["in_rate"] == LIVE_IN_RATE
    assert status["out_rate"] == LIVE_OUT_RATE
    assert "test-secret-key" not in str(status)


def test_live_voice_status_respects_config_and_missing_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    status = live_voice_status(
        {
            "security": {"allow_network": True},
            "live_voice": {"model": "custom-live-model", "voice": "Kore"},
        }
    )
    assert status["available"] is False
    assert status["allow_network"] is True
    assert status["has_key"] is False
    assert status["model"] == "custom-live-model"
    assert status["voice"] == "Kore"


def test_api_live_status_endpoint_hides_key(monkeypatch):
    monkeypatch.setattr(api_app, "load_local_env", lambda *_a, **_kw: None, raising=False)
    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_network": False}}, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-value")
    client = TestClient(api_app.app)
    resp = client.get("/api/v1/live/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["allow_network"] is False
    assert body["available"] is False
    assert "super-secret-value" not in resp.text


def test_api_live_ws_fails_closed_when_network_disabled(monkeypatch):
    import core.env_setup as env_setup

    monkeypatch.setattr(env_setup, "load_local_env", lambda *_a, **_kw: None)
    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_network": False}}, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    client = TestClient(api_app.app)
    with client.websocket_connect("/api/v1/live/ws") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["reason"] == "network"


def test_api_live_ws_fails_closed_when_key_missing(monkeypatch):
    import core.env_setup as env_setup

    monkeypatch.setattr(env_setup, "load_local_env", lambda *_a, **_kw: None)
    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_network": True}}, raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    client = TestClient(api_app.app)
    with client.websocket_connect("/api/v1/live/ws") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["reason"] == "key"
