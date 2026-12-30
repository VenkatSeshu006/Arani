"""Unit tests for real-time local speech streaming (VAD + wake word + stop + fragments)."""

from __future__ import annotations

import base64
import io
import struct
import wave

from fastapi.testclient import TestClient

import api.app as api_app
import tools.speech as speech_mod


def _pcm_tone(samples: int = 1600, amplitude: int = 8000) -> bytes:
    """Generate simple mono 16-bit PCM square-like loud frames to trigger EnergyVAD."""
    return b"".join(struct.pack("<h", amplitude if i % 40 < 20 else -amplitude) for i in range(samples))


def _pcm_silence(samples: int = 1600) -> bytes:
    return b"\x00\x00" * samples


def test_pcm16_to_wav_bytes_produces_valid_wav():
    pcm = _pcm_tone(800, 3000)
    wav = speech_mod.pcm16_to_wav_bytes(pcm, rate=16000)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.readframes(800) == pcm


def test_speech_stream_vad_transcript_and_stop_command(monkeypatch):
    replies = iter([
        {"success": True, "text": "open calculator", "backend": "mock"},
        {"success": True, "text": "stop", "backend": "mock"},
    ])
    monkeypatch.setattr(speech_mod, "transcribe_wav_bytes", lambda _wav, language="en-US", **_kw: next(replies))

    client = TestClient(api_app.app)
    with client.websocket_connect("/api/v1/speech/stream") as ws:
        init = ws.receive_json()
        assert init["type"] == "state" and init["state"] == "listening"

        # 1st utterance: voiced (>=90 ms) then silence (>=500 ms)
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_tone(2400)).decode("ascii")})
        assert ws.receive_json()["state"] == "speech"
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_silence(9600)).decode("ascii")})
        assert ws.receive_json()["state"] == "transcribing"
        tr = ws.receive_json()
        assert tr["type"] == "transcript"
        assert tr["text"] == "open calculator"
        assert tr["wake_triggered"] is False
        assert ws.receive_json()["state"] == "listening"

        # 2nd utterance: stop command -> interrupted + stop_command
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_tone(2400)).decode("ascii")})
        assert ws.receive_json()["state"] == "speech"
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_silence(9600)).decode("ascii")})
        assert ws.receive_json()["state"] == "transcribing"
        assert ws.receive_json()["type"] == "interrupted"
        stop_msg = ws.receive_json()
        assert stop_msg["type"] == "stop_command"
        assert stop_msg["text"] == "stop"
        assert ws.receive_json()["state"] == "listening"


def test_speech_stream_wake_word_and_fragment_stitching(monkeypatch):
    replies = iter([
        {"success": True, "text": "what is the weather", "backend": "mock"},
        {"success": True, "text": "hey arani open", "backend": "mock"},
        {"success": True, "text": "notepad", "backend": "mock"},
    ])
    monkeypatch.setattr(speech_mod, "transcribe_wav_bytes", lambda _wav, language="en-US", **_kw: next(replies))

    client = TestClient(api_app.app)
    with client.websocket_connect("/api/v1/speech/stream?require_wake=1") as ws:
        init = ws.receive_json()
        assert init["require_wake"] is True
        assert init["wake_word"] == "Arani"

        # Reject invalid wake word
        ws.send_json({"type": "config", "wake_word": "hi"})
        assert ws.receive_json()["type"] == "error"

        # 1st utterance: no wake word -> ignored
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_tone(2400)).decode("ascii")})
        ws.receive_json()  # speech
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_silence(9600)).decode("ascii")})
        ws.receive_json()  # transcribing
        ign = ws.receive_json()
        assert ign["type"] == "ignored"
        assert ign["reason"] == "no_wake_word"
        ws.receive_json()  # listening

        # 2nd + 3rd utterances: fragment stitched across pause, then wake-word stripped
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_tone(2400)).decode("ascii")})
        ws.receive_json()  # speech
        ws.send_json({"type": "audio", "data": base64.b64encode(_pcm_silence(9600)).decode("ascii")})
        ws.receive_json()  # transcribing
        tr = ws.receive_json()
        assert tr["type"] == "transcript"
        assert tr["text"] == "open"
        assert tr["wake_triggered"] is True
        ws.receive_json()  # listening

        # Finish with stop
        ws.send_json({"type": "stop"})
