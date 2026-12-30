"""Unit tests for Remote Mobile HUD HTML, HTTPS auth/expiry, and pairing management API."""

from __future__ import annotations

import secrets

from fastapi.testclient import TestClient

import api.app as api_app
from core.kanban import KanbanBoard
from integrations.phone_sync import build_pairing_url, create_bridge


def test_pairing_url_keeps_token_in_fragment():
    url = build_pairing_url("192.168.1.5", 8768, "secret-token-123")
    assert url == "https://192.168.1.5:8768/#token=secret-token-123"


def test_phone_sync_serves_remote_hud_and_enforces_https_auth(tmp_path):
    token = secrets.token_urlsafe(32)
    board = KanbanBoard(tmp_path / "kanban.db")
    bridge = create_bridge(board, token)

    https_client = TestClient(bridge, base_url="https://testserver")
    hud = https_client.get("/")
    assert hud.status_code == 200
    assert "ARANI REMOTE HUD" in hud.text

    assert https_client.get("/status").status_code == 403
    ok = https_client.get("/status", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    assert ok.json()["ok"] is True
    assert ok.json()["expires_in_seconds"] > 0

    http_client = TestClient(bridge, base_url="http://testserver")
    assert http_client.get("/status", headers={"Authorization": f"Bearer {token}"}).status_code == 403


def test_api_remote_pair_list_and_revoke():
    api_app._remote_sessions.clear()
    client = TestClient(api_app.app)

    bad_host = client.post("/api/v1/remote/pair", json={"host": "evil.com/path?x=1"})
    assert bad_host.status_code == 400

    pair = client.post("/api/v1/remote/pair", json={"label": "Pixel", "ttl_seconds": 1800, "host": "192.168.1.9"})
    assert pair.status_code == 200
    body = pair.json()
    sid = body["id"]
    assert body["pairing_url"].startswith("https://192.168.1.9:8768/#token=")

    listed = client.get("/api/v1/remote/sessions")
    assert listed.status_code == 200
    sessions = listed.json()["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["id"] == sid
    assert "token" not in sessions[0]

    assert client.delete(f"/api/v1/remote/sessions/{sid}").status_code == 200
    assert client.delete(f"/api/v1/remote/sessions/{sid}").status_code == 404
