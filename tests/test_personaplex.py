"""Unit tests for NVIDIA PersonaPlex adapter, framing, and fail-closed WebSocket bridge."""

from __future__ import annotations

from fastapi.testclient import TestClient

import api.app as api_app
import core.env_setup as env_setup
from tools.personaplex import (
    DEFAULT_PERSONAPLEX_VOICE,
    MSG_AUDIO,
    MSG_HANDSHAKE,
    MSG_TEXT,
    build_personaplex_ws_url,
    decode_frame,
    encode_frame,
    personaplex_status,
)


def test_personaplex_status_fails_closed_and_hides_key(monkeypatch):
    monkeypatch.setenv("PERSONAPLEX_URL", "https://gpu.example:8998")
    monkeypatch.setenv("PERSONAPLEX_API_KEY", "super-secret-pp")

    st = personaplex_status({"security": {"allow_network": False}})
    assert st["available"] is False
    assert st["configured"] is True
    assert st["has_key"] is True
    assert st["voice_prompt"] == DEFAULT_PERSONAPLEX_VOICE
    assert "super-secret-pp" not in str(st)

    st_on = personaplex_status({"security": {"allow_network": True}})
    assert st_on["available"] is True
    assert "super-secret-pp" not in str(st_on)


def test_build_personaplex_ws_url_converts_scheme_and_params():
    url = build_personaplex_ws_url(
        "https://localhost:8998",
        voice_prompt="NATM1.pt",
        text_prompt="Speak Spanish concisely.",
        api_key="tok123",
    )
    assert url.startswith("wss://localhost:8998/api/chat?")
    assert "voice_prompt=NATM1.pt" in url
    assert "text_prompt=Speak+Spanish+concisely." in url
    assert "api_key=tok123" in url


def test_frame_encode_decode_roundtrip():
    assert decode_frame(b"") is None
    assert decode_frame(encode_frame(MSG_HANDSHAKE)) == (MSG_HANDSHAKE, b"")
    assert decode_frame(encode_frame(MSG_AUDIO, b"\x01\x02\x03")) == (MSG_AUDIO, b"\x01\x02\x03")
    assert decode_frame(encode_frame(MSG_TEXT, b"hello")) == (MSG_TEXT, b"hello")


def test_api_personaplex_status_and_ws_fail_closed(monkeypatch):
    monkeypatch.setattr(env_setup, "load_local_env", lambda *_a, **_kw: None)
    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_network": False}}, raising=False)
    monkeypatch.setenv("PERSONAPLEX_URL", "http://127.0.0.1:8998")
    monkeypatch.setenv("PERSONAPLEX_API_KEY", "secret-val")

    client = TestClient(api_app.app)
    resp = client.get("/api/v1/personaplex/status")
    assert resp.status_code == 200
    assert resp.json()["available"] is False
    assert "secret-val" not in resp.text

    with client.websocket_connect("/api/v1/personaplex/ws") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["reason"] == "network"

    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_network": True}}, raising=False)
    monkeypatch.delenv("PERSONAPLEX_URL", raising=False)
    with client.websocket_connect("/api/v1/personaplex/ws") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["reason"] == "url"


def test_personaplex_ws_tags_audio_frames_as_opus(monkeypatch):
    import base64
    import websockets

    class FakeUpstream:
        def __init__(self):
            self.sent = []
            self._frames = [encode_frame(MSG_HANDSHAKE), encode_frame(MSG_AUDIO, b"OPUSPKT"), encode_frame(MSG_TEXT, b"hi")]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def send(self, data):
            self.sent.append(data)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._frames:
                raise StopAsyncIteration
            return self._frames.pop(0)

    monkeypatch.setattr(env_setup, "load_local_env", lambda *_a, **_kw: None)
    monkeypatch.setattr(api_app.gateway, "config", {"security": {"allow_network": True}}, raising=False)
    monkeypatch.setenv("PERSONAPLEX_URL", "http://127.0.0.1:8998")
    monkeypatch.setattr(websockets, "connect", lambda *_a, **_kw: FakeUpstream())

    client = TestClient(api_app.app)
    with client.websocket_connect("/api/v1/personaplex/ws") as ws:
        assert ws.receive_json()["state"] == "connecting"
        assert ws.receive_json()["state"] == "listening"
        audio = ws.receive_json()
        assert audio["type"] == "audio"
        assert audio["codec"] == "opus"
        assert audio["rate"] == 24000
        assert base64.b64decode(audio["data"]) == b"OPUSPKT"
        tr = ws.receive_json()
        assert tr == {"type": "transcript", "role": "assistant", "text": "hi"}
