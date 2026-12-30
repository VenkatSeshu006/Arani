"""Unit tests for Windows Wi-Fi status and toggle control."""

from __future__ import annotations

import subprocess
import sys

from fastapi.testclient import TestClient

import api.app as api_app
import tools.desktop_actions as da


def test_wifi_status_parses_netsh_output(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    outputs = [
        subprocess.CompletedProcess([], 0, stdout="    Name                   : Wi-Fi\n    State                  : connected\n    SSID                   : HomeNet\n    Signal                 : 88%\n", stderr=""),
        subprocess.CompletedProcess([], 0, stdout="Enabled        Dedicated      Wi-Fi\n", stderr=""),
    ]
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_kw: outputs.pop(0))
    st = da.wifi_status()
    assert st["available"] is True
    assert st["state"] == "on"
    assert st["interface"] == "Wi-Fi"
    assert st["ssid"] == "HomeNet"
    assert st["signal"] == "88%"


def test_wifi_setting_rejects_invalid_and_toggles_cleanly(monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(da, "wifi_status", lambda: {"available": True, "state": "on", "interface": "Wi-Fi"})
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda cmd, **_kw: (calls.append(cmd), subprocess.CompletedProcess(cmd, 0, "", ""))[1],
    )
    try:
        da.setting("wifi", "maybe")
        assert False, "expected ValueError"
    except ValueError:
        pass
    assert da.setting("wifi", "off") == "on"  # reflects mocked wifi_status() after netsh call
    assert calls[0][:4] == ["netsh", "interface", "set", "interface"]
    assert "admin=disabled" in calls[0]


def test_api_wifi_endpoints(monkeypatch):
    monkeypatch.setattr(da, "wifi_status", lambda: {"available": True, "state": "on", "interface": "Wi-Fi", "ssid": "Lab", "signal": "92%"})
    monkeypatch.setattr(da, "setting", lambda kind, val: val if kind == "wifi" else "unknown")

    client = TestClient(api_app.app)
    r = client.get("/api/v1/system/wifi")
    assert r.status_code == 200
    assert r.json()["ssid"] == "Lab"

    bad = client.post("/api/v1/system/wifi", json={"state": "banana"})
    assert bad.status_code == 400

    ok = client.post("/api/v1/system/wifi", json={"state": "off"})
    assert ok.status_code == 200
    assert ok.json() == {"ok": True, "state": "off"}
