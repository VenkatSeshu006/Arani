"""Local-first Speech-to-Text (STT) and Text-to-Speech (TTS) engine for Arani."""

from __future__ import annotations

import base64
from importlib.util import find_spec
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from tempfile import NamedTemporaryFile
from typing import Any
import wave


MAX_AUDIO_BYTES = 10 * 1024 * 1024


def _has_faster_whisper() -> bool:
    return find_spec("faster_whisper") is not None


def _is_windows() -> bool:
    return os.name == "nt"


def _is_macos() -> bool:
    return sys.platform == "darwin"


def _has_cmd(name: str) -> bool:
    return shutil.which(name) is not None


def pcm16_to_wav_bytes(pcm: bytes, rate: int = 16000) -> bytes:
    """Wrap raw mono 16-bit little-endian PCM bytes in a WAV container."""
    aligned = pcm[: len(pcm) // 2 * 2]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(rate))
        wf.writeframes(aligned)
    return buf.getvalue()


def _resolve_speech_config(config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = config if isinstance(config, dict) else {}
    sc = cfg.get("speech") if isinstance(cfg.get("speech"), dict) else {}
    return {
        "stt_pref": str(sc.get("stt_backend") or "auto").strip().lower(),
        "tts_pref": str(sc.get("tts_backend") or "auto").strip().lower(),
        "language": str(sc.get("language") or "en-US").strip(),
        "rate": int(sc.get("rate") or 0),
        "piper_model": str(sc.get("piper_model") or "").strip(),
        "elevenlabs_voice_id": str(sc.get("elevenlabs_voice_id") or "21m00Tcm4TlvDq8ikWAM").strip(),
        "allow_network": bool((cfg.get("security") or {}).get("allow_network", False)),
    }


def _select_stt_backend(pref: str) -> str | None:
    has_whisper = _has_faster_whisper()
    win = _is_windows()
    if pref == "none":
        return None
    if pref == "faster_whisper":
        return "faster_whisper" if has_whisper else None
    if pref == "windows_system_speech":
        return "windows_system_speech" if win else None
    return "faster_whisper" if has_whisper else ("windows_system_speech" if win else None)


def _select_tts_backend(pref: str, sc: dict[str, Any] | None = None) -> str | None:
    if pref == "none":
        return None
    if pref == "piper":
        model_path = (sc or {}).get("piper_model", "")
        return "piper" if (_has_cmd("piper") and bool(model_path) and Path(model_path).is_file()) else None
    if pref == "elevenlabs":
        has_key = bool(os.environ.get("ELEVENLABS_API_KEY", "").strip())
        return "elevenlabs" if ((sc or {}).get("allow_network") and has_key) else None
    if pref == "windows_system_speech":
        return "windows_system_speech" if _is_windows() else None
    if pref == "macos_say":
        return "macos_say" if (_is_macos() and _has_cmd("say")) else None
    if pref in ("espeak_ng", "espeak"):
        cmd = "espeak-ng" if pref == "espeak_ng" else "espeak"
        return pref if _has_cmd(cmd) else None
    if _is_windows():
        return "windows_system_speech"
    if _is_macos() and _has_cmd("say"):
        return "macos_say"
    if _has_cmd("espeak-ng"):
        return "espeak_ng"
    if _has_cmd("espeak"):
        return "espeak"
    return None


def speech_status(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Report backend STT and TTS readiness honoring optional `config['speech']` selection."""
    from tools.wake_word import DEFAULT_WAKE_NAME

    sc = _resolve_speech_config(config)
    stt_backend = _select_stt_backend(sc["stt_pref"])
    tts_backend = _select_tts_backend(sc["tts_pref"], sc)
    return {
        "stt_available": stt_backend is not None,
        "tts_available": tts_backend is not None,
        "stt_backend": stt_backend,
        "tts_backend": tts_backend,
        "stt_configured": sc["stt_pref"],
        "tts_configured": sc["tts_pref"],
        "language": sc["language"],
        "rate": sc["rate"],
        "streaming_available": stt_backend is not None,
        "wake_word": DEFAULT_WAKE_NAME,
    }


def speak_text(
    text: str,
    *,
    play_local: bool = False,
    rate: int | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Synthesize speech from text using Arani's configured local TTS backend."""
    clean = " ".join(str(text or "").split())[:2000]
    if not clean:
        return {"success": False, "error": "Text is required for speech synthesis."}
    sc = _resolve_speech_config(config)
    backend = _select_tts_backend(sc["tts_pref"], sc)
    if backend is None:
        return {"success": False, "error": f"Local TTS unavailable (speech.tts_backend={sc['tts_pref']!r})."}

    bounded_rate = max(-5, min(int(sc["rate"] if rate is None else rate), 5))
    tmp_path: Path | None = None
    try:
        if backend == "piper":
            with NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_path = Path(tf.name)
            proc = subprocess.run(
                ["piper", "--model", sc["piper_model"], "--output_file", str(tmp_path)],
                input=clean,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if proc.returncode != 0:
                return {"success": False, "error": (proc.stderr or proc.stdout or "Piper TTS failed").strip()[:300]}
            wav_data = tmp_path.read_bytes()
            if not wav_data:
                return {"success": False, "error": "Piper produced empty audio output."}
            return {
                "success": True,
                "audio_base64": base64.b64encode(wav_data).decode("ascii"),
                "mime_type": "audio/wav",
                "backend": "piper",
            }

        if backend == "elevenlabs":
            import json
            import re
            import urllib.request

            api_key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
            voice_id = sc["elevenlabs_voice_id"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", voice_id):
                return {"success": False, "error": "Invalid ElevenLabs voice ID format."}
            req = urllib.request.Request(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                data=json.dumps({"text": clean, "model_id": "eleven_multilingual_v2"}).encode("utf-8"),
                headers={
                    "xi-api-key": api_key,
                    "Content-Type": "application/json",
                    "Accept": "audio/mpeg",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                mp3 = resp.read()
            if not mp3:
                return {"success": False, "error": "ElevenLabs returned empty audio."}
            return {
                "success": True,
                "audio_base64": base64.b64encode(mp3).decode("ascii"),
                "mime_type": "audio/mpeg",
                "backend": "elevenlabs",
            }

        if backend == "macos_say":
            wpm = max(120, min(260, 180 + bounded_rate * 15))
            if not play_local:
                with NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                    tmp_path = Path(tf.name)
                cmd = ["say", "-r", str(wpm), "-o", str(tmp_path), "--data-format=LEI16@22050", clean]
            else:
                cmd = ["say", "-r", str(wpm), clean]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25, check=False)
            if proc.returncode != 0:
                return {"success": False, "error": (proc.stderr or proc.stdout or "macOS say failed").strip()[:300]}
            if tmp_path is not None:
                wav_data = tmp_path.read_bytes()
                if not wav_data:
                    return {"success": False, "error": "TTS produced empty audio output."}
                return {
                    "success": True,
                    "audio_base64": base64.b64encode(wav_data).decode("ascii"),
                    "mime_type": "audio/wav",
                    "backend": "macos_say",
                }
            return {"success": True, "played_local": True, "backend": "macos_say"}

        if backend in ("espeak_ng", "espeak"):
            exe = "espeak-ng" if backend == "espeak_ng" else "espeak"
            wpm = max(120, min(260, 175 + bounded_rate * 15))
            if not play_local:
                with NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                    tmp_path = Path(tf.name)
                cmd = [exe, "-s", str(wpm), "-w", str(tmp_path), clean]
            else:
                cmd = [exe, "-s", str(wpm), clean]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25, check=False)
            if proc.returncode != 0:
                return {"success": False, "error": (proc.stderr or proc.stdout or f"{exe} failed").strip()[:300]}
            if tmp_path is not None:
                wav_data = tmp_path.read_bytes()
                if not wav_data:
                    return {"success": False, "error": "TTS produced empty audio output."}
                return {
                    "success": True,
                    "audio_base64": base64.b64encode(wav_data).decode("ascii"),
                    "mime_type": "audio/wav",
                    "backend": backend,
                }
            return {"success": True, "played_local": True, "backend": backend}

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


def transcribe_wav_bytes(
    wav_bytes: bytes,
    *,
    language: str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Transcribe WAV audio bytes using Arani's configured local STT backend."""
    if not isinstance(wav_bytes, (bytes, bytearray)) or not wav_bytes:
        return {"success": False, "error": "Audio bytes are required."}
    if len(wav_bytes) > MAX_AUDIO_BYTES:
        return {"success": False, "error": "Audio exceeds 10 MB limit."}
    sc = _resolve_speech_config(config)
    backend = _select_stt_backend(sc["stt_pref"])
    if backend is None:
        return {"success": False, "error": f"No local STT backend available (speech.stt_backend={sc['stt_pref']!r})."}
    lang = language or sc["language"]

    tmp_path: Path | None = None
    try:
        with NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tf.write(wav_bytes)
            tmp_path = Path(tf.name)

        if backend == "faster_whisper":
            from faster_whisper import WhisperModel
            model = WhisperModel("base", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(str(tmp_path), language=lang.split("-")[0])
            text = " ".join(seg.text.strip() for seg in segments).strip()
            from tools.audio_vad import clean_transcript
            return {"success": True, "text": clean_transcript(text), "backend": "faster_whisper"}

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
