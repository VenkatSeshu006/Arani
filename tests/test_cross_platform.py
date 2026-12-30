"""Unit tests for macOS and Linux cross-platform speech & OS controls."""

from __future__ import annotations

import shutil
import subprocess
import sys

import tools.desktop_actions as da
import tools.speech as speech_mod


def test_speech_auto_selects_macos_say_and_linux_espeak(monkeypatch):
    monkeypatch.setattr(speech_mod, "_is_windows", lambda: False)
    monkeypatch.setattr(speech_mod, "_is_macos", lambda: True)
    monkeypatch.setattr(speech_mod, "_has_cmd", lambda c: c == "say")
    assert speech_mod.speech_status()["tts_backend"] == "macos_say"

    monkeypatch.setattr(speech_mod, "_is_macos", lambda: False)
    monkeypatch.setattr(speech_mod, "_has_cmd", lambda c: c == "espeak-ng")
    assert speech_mod.speech_status()["tts_backend"] == "espeak_ng"


def test_macos_wifi_and_theme_use_native_commands(monkeypatch):
    seen: list[list[str]] = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda c: f"/usr/bin/{c}" if c in {"networksetup", "osascript"} else None)

    def fake_run(cmd, **_kw):
        seen.append(cmd)
        if "-getairportpower" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "Wi-Fi Power (en0): On\n", "")
        if "get dark mode" in " ".join(cmd):
            return subprocess.CompletedProcess(cmd, 0, "true\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert da.wifi_status()["state"] == "on"
    assert da.setting("theme", "dark") == "dark"
    assert any("networksetup" in c[0] for c in seen)
    assert any("osascript" in c[0] for c in seen)


def test_linux_wifi_and_volume_use_nmcli_and_pactl(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda c: f"/usr/bin/{c}" if c in {"nmcli", "pactl", "gsettings"} else None)

    def fake_run(cmd, **_kw):
        if cmd[:3] == ["nmcli", "radio", "wifi"] and len(cmd) == 3:
            return subprocess.CompletedProcess(cmd, 0, "disabled\n", "")
        if cmd[:2] == ["pactl", "get-sink-volume"]:
            return subprocess.CompletedProcess(cmd, 0, "Volume: front-left: 42% / -20dB\n", "")
        if cmd[:2] == ["gsettings", "get"]:
            return subprocess.CompletedProcess(cmd, 0, "'prefer-light'\n", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert da.wifi_status()["state"] == "off"
    assert da.setting("volume", 42) == "42"
    assert da.setting("theme", "light") == "light"
