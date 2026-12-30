"""Unit tests for optional Piper local neural TTS and fail-closed ElevenLabs cloud TTS."""

from __future__ import annotations

import base64
import io
import subprocess
import urllib.request

import tools.speech as speech_mod


def test_elevenlabs_fails_closed_without_network_or_key(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "secret-11labs")
    st_net_off = speech_mod.speech_status({"security": {"allow_network": False}, "speech": {"tts_backend": "elevenlabs"}})
    assert st_net_off["tts_available"] is False

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    st_no_key = speech_mod.speech_status({"security": {"allow_network": True}, "speech": {"tts_backend": "elevenlabs"}})
    assert st_no_key["tts_available"] is False


def test_elevenlabs_synthesizes_mp3_when_enabled(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=20: FakeResp(b"ID3FAKE"))
    res = speech_mod.speak_text(
        "hello world",
        config={"security": {"allow_network": True}, "speech": {"tts_backend": "elevenlabs"}},
    )
    assert res["success"] is True
    assert res["backend"] == "elevenlabs"
    assert res["mime_type"] == "audio/mpeg"
    assert base64.b64decode(res["audio_base64"]) == b"ID3FAKE"


def test_elevenlabs_rejects_invalid_voice_id(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    res = speech_mod.speak_text(
        "hello",
        config={
            "security": {"allow_network": True},
            "speech": {"tts_backend": "elevenlabs", "elevenlabs_voice_id": "../bad/path"},
        },
    )
    assert res["success"] is False
    assert "Invalid ElevenLabs voice ID" in res["error"]


def test_piper_tts_invokes_cli_with_configured_model(monkeypatch, tmp_path):
    model = tmp_path / "en_US-lessac-medium.onnx"
    model.write_bytes(b"ONNX")
    monkeypatch.setattr(speech_mod, "_has_cmd", lambda c: c == "piper")

    def fake_run(cmd, input="", **_kw):
        assert cmd[0] == "piper"
        out_path = cmd[cmd.index("--output_file") + 1]
        open(out_path, "wb").write(b"RIFFPIPER")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = speech_mod.speak_text(
        "hi from piper",
        config={"speech": {"tts_backend": "piper", "piper_model": str(model)}},
    )
    assert res["success"] is True
    assert res["backend"] == "piper"
    assert base64.b64decode(res["audio_base64"]) == b"RIFFPIPER"
