"""Local-first Speech-to-Text (STT) and Text-to-Speech (TTS) engine for Arani."""

from __future__ import annotations

import base64
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import threading
from tempfile import NamedTemporaryFile
from typing import Any


MAX_AUDIO_BYTES = 10 * 1024 * 1024


def _has_faster_whisper() -> bool:
    return find_spec("faster_whisper") is not None


def _is_windows() -> bool:
    return os.name == "nt"


def speech_status() -> dict[str, Any]:
    """Report backend STT and TTS readiness without relying on browser APIs."""
    has_whisper = _has_faster_whisper()
    win = _is_windows()
    stt_backend = "faster_whisper" if has_whisper else ("windows_system_speech" if win else None)
    tts_backend = "windows_system_speech" if win else None
    return {
        "stt_available": stt_backend is not None,
        "tts_available": tts_backend is not None,
        "stt_backend": stt_backend,
        "tts_backend": tts_backend,
    }


def speak_text(text: str, *, play_local: bool = False, rate: int = 0) -> dict[str, Any]:
    """Synthesize speech from text using Arani's local TTS backend."""
    clean = " ".join(str(text or "").split())[:2000]
    if not clean:
        return {"success": False, "error": "Text is required for speech synthesis."}
    if not _is_windows():
        return {"success": False, "error": "Local TTS requires Windows System.Speech."}

    bounded_rate = max(-5, min(int(rate or 0), 5))
    tmp_path: Path | None = None
    try:
        if not play_local:
            with NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_path = Path(tf.name)
            ps = (
                "$ErrorActionPreference = 'Stop'; "
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Rate = {bounded_rate}; "
                "$s.SetOutputToWaveFile($env:ARANI_TTS_OUT); "
                "$s.Speak($env:ARANI_TTS_TEXT); "
                "$s.SetOutputToNull(); "
                "$s.Dispose()"
            )
            env = {**os.environ, "ARANI_TTS_OUT": str(tmp_path), "ARANI_TTS_TEXT": clean}
        else:
            ps = (
                "$ErrorActionPreference = 'Stop'; "
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Rate = {bounded_rate}; "
                "$s.Speak($env:ARANI_TTS_TEXT); "
                "$s.Dispose()"
            )
            env = {**os.environ, "ARANI_TTS_TEXT": clean}

        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            env=env,
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if proc.returncode != 0:
            return {"success": False, "error": (proc.stderr or proc.stdout or "TTS failed").strip()[:300]}
        if tmp_path is not None:
            wav_data = tmp_path.read_bytes()
            if not wav_data:
                return {"success": False, "error": "TTS produced empty audio output."}
            audio_b64 = base64.b64encode(wav_data).decode("ascii")
            return {
                "success": True,
                "audio_base64": audio_b64,
                "mime_type": "audio/wav",
                "backend": "windows_system_speech",
            }
        return {"success": True, "played_local": True, "backend": "windows_system_speech"}
    except Exception as exc:
        return {"success": False, "error": str(exc)[:300]}
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def transcribe_wav_bytes(wav_bytes: bytes, *, language: str = "en-US") -> dict[str, Any]:
    """Transcribe WAV audio bytes using Arani's local STT backend."""
    if not isinstance(wav_bytes, (bytes, bytearray)) or not wav_bytes:
        return {"success": False, "error": "Audio bytes are required."}
    if len(wav_bytes) > MAX_AUDIO_BYTES:
        return {"success": False, "error": "Audio exceeds 10 MB limit."}

    tmp_path: Path | None = None
    try:
        with NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tf.write(wav_bytes)
            tmp_path = Path(tf.name)

        if _has_faster_whisper():
            from faster_whisper import WhisperModel
            model = WhisperModel("base", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(str(tmp_path), language=language.split("-")[0])
            text = " ".join(seg.text.strip() for seg in segments).strip()
            from tools.audio_vad import clean_transcript
            return {"success": True, "text": clean_transcript(text), "backend": "faster_whisper"}

        if not _is_windows():
            return {"success": False, "error": "No local STT backend available (install faster-whisper)."}

        ps = (
            "$ErrorActionPreference = 'Stop'; "
            "Add-Type -AssemblyName System.Speech; "
            "$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
            "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
            "$r.SetInputToWaveFile($env:ARANI_STT_IN); "
            "$res = $r.Recognize(); "
            "if ($res -ne $null) { Write-Output $res.Text }; "
            "$r.Dispose()"
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            env={**os.environ, "ARANI_STT_IN": str(tmp_path)},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
        )
        if proc.returncode != 0:
            return {"success": False, "error": (proc.stderr or proc.stdout or "STT failed").strip()[:300]}
        from tools.audio_vad import clean_transcript
        return {
            "success": True,
            "text": clean_transcript((proc.stdout or "").strip()),
            "backend": "windows_system_speech",
        }
    except Exception as exc:
        return {"success": False, "error": str(exc)[:300]}
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


_microphone = threading.Lock()


def listen_microphone(timeout_seconds: int = 6) -> dict[str, Any]:
    if not _microphone.acquire(blocking=False):
        return {"success": False, "error": "Microphone is already in use."}
    try:
        return _capture_utterance(timeout_seconds)
    finally:
        _microphone.release()


def _capture_utterance(timeout_seconds: int) -> dict[str, Any]:
    """Capture one utterance from the default local microphone via Windows System.Speech."""
    if not _is_windows():
        return {"success": False, "error": "Local microphone recognition requires Windows System.Speech."}
    bounded = max(2, min(int(timeout_seconds or 6), 20))
    ps = (
        "$ErrorActionPreference = 'Stop'; "
        "Add-Type -AssemblyName System.Speech; "
        "$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
        "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
        "$r.SetInputToDefaultAudioDevice(); "
        f"$res = $r.Recognize([TimeSpan]::FromSeconds({bounded})); "
        "if ($res -ne $null) { Write-Output $res.Text }; "
        "$r.Dispose()"
    )
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=bounded + 10,
            check=False,
        )
        if proc.returncode != 0:
            return {"success": False, "error": (proc.stderr or proc.stdout or "Microphone STT failed").strip()[:300]}
        from tools.audio_vad import clean_transcript
        return {
            "success": True,
            "text": clean_transcript((proc.stdout or "").strip()),
            "backend": "windows_system_speech",
        }
    except Exception as exc:
        return {"success": False, "error": str(exc)[:300]}
