"""Tests for typed WebSocket protocol, JSON Schema export, evented subscriptions, and idempotency keys."""

from __future__ import annotations

from fastapi.testclient import TestClient

import api.app as app_mod


def test_ws_schema_and_typed_validation():
    client = TestClient(app_mod.app)
    r = client.get("/api/v1/ws/schema")
    assert r.status_code == 200
    schema = r.json()
    assert "idempotency_key" in schema["request"]["properties"]
    assert "idempotency_replayed" in schema["response"]["properties"]

    with client.websocket_connect("/api/v1/ws") as ws:
        ws.send_json({"id": "1", "type": "unknown_method"})
        err = ws.receive_json()
        assert err["type"] == "error" and err["ok"] is False


def test_ws_subscriptions_and_idempotency_replay(monkeypatch):
    calls = []

    def _fake_handle_message(prompt, channel, user, event_callback=None):
        calls.append((prompt, channel, user))
        if event_callback is not None:
            event_callback({"step": 1, "note": "working"})
        return {"intent": "CHAT", "status": "completed", "answer": f"echo:{prompt}"}

    monkeypatch.setattr(app_mod.gateway, "handle_message", _fake_handle_message)
    client = TestClient(app_mod.app)

    with client.websocket_connect("/api/v1/ws") as ws:
        ws.send_json({"id": "sub1", "type": "subscribe", "topics": ["agent", "health"]})
        sub = ws.receive_json()
        assert sub["type"] == "subscribed"
        assert sub["payload"]["topics"] == ["agent", "health"]

        ws.send_json({"id": "c1", "type": "chat", "prompt": "hi", "idempotency_key": "k-123"})
        # Receive either pushed agent event + chat_result
        frames = [ws.receive_json()]
        if frames[0]["type"] == "event":
            frames.append(ws.receive_json())
        result = frames[-1]
        assert result["type"] == "chat_result"
        assert result["idempotency_replayed"] is False
        assert result["payload"]["answer"] == "echo:hi"

        # Replay with same idempotency_key -> no second execution
        ws.send_json({"id": "c2", "type": "chat", "prompt": "hi", "idempotency_key": "k-123"})
        replay = ws.receive_json()
        assert replay["type"] == "chat_result"
        assert replay["idempotency_replayed"] is True
        assert replay["payload"]["answer"] == "echo:hi"

        # Reusing same key with different prompt -> error
        ws.send_json({"id": "c3", "type": "chat", "prompt": "different", "idempotency_key": "k-123"})
        conflict = ws.receive_json()
        assert conflict["type"] == "error" and conflict["ok"] is False

    assert len(calls) == 1
