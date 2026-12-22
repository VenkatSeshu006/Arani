"""Typed WebSocket protocol, evented subscriptions, and idempotency for Arani Gateway."""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import threading
from typing import Any, Literal

from pydantic import BaseModel, Field

VALID_TOPICS: frozenset[str] = frozenset({"agent", "presence", "health", "tick", "approvals", "canvas", "*"})


class WSRequestFrame(BaseModel):
    id: str = ""
    type: Literal["ping", "status", "health", "subscribe", "unsubscribe", "chat", "task", "node.invoke"]
    prompt: str = ""
    channel: str = "ws"
    user: str = "local"
    topics: list[str] = Field(default_factory=list)
    idempotency_key: str = ""
    node_id: str = ""
    command: str = ""
    device_token: str = ""
    approved: bool = False
    params: dict[str, Any] = Field(default_factory=dict)


class WSResponseFrame(BaseModel):
    id: str = ""
    type: Literal["pong", "status", "health", "subscribed", "unsubscribed", "event", "chat_result", "node_result", "error"]
    ok: bool = True
    topic: str = ""
    idempotency_replayed: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)


def ws_json_schema() -> dict[str, Any]:
    """Return JSON Schemas for typed WebSocket request and response frames."""
    return {
        "request": WSRequestFrame.model_json_schema(),
        "response": WSResponseFrame.model_json_schema(),
    }


class WSIdempotencyCache:
    """Thread-safe idempotency cache optionally backed by UISessionStore."""

    def __init__(self, store=None, max_entries: int = 512):
        self._store = store
        self._max = max(16, int(max_entries))
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, tuple[str, dict[str, Any]]] = OrderedDict()

    @staticmethod
    def _hash_payload(payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, key: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        clean = str(key or "").strip()
        if not clean:
            return None
        req_hash = self._hash_payload(payload)
        with self._lock:
            hit = self._entries.get(clean)
            if hit is not None:
                if hit[0] != req_hash:
                    raise ValueError(f"Idempotency key '{clean}' reused with different parameters.")
                self._entries.move_to_end(clean)
                return dict(hit[1])
        return None

    def put(self, key: str, payload: dict[str, Any], result: dict[str, Any]) -> None:
        clean = str(key or "").strip()
        if not clean:
            return
        req_hash = self._hash_payload(payload)
        with self._lock:
            self._entries[clean] = (req_hash, dict(result))
            self._entries.move_to_end(clean)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
        if self._store is not None and hasattr(self._store, "save_idempotency"):
            try:
                self._store.save_idempotency(clean, req_hash, str(result.get("task_id") or clean))
            except Exception:
                pass


class WSConnectionHub:
    """Tracks connected WebSocket clients and their topic subscriptions."""

    def __init__(self):
        self._subs: dict[Any, set[str]] = {}
        self._lock = threading.Lock()

    def register(self, ws: Any) -> None:
        with self._lock:
            self._subs.setdefault(ws, set())

    def unregister(self, ws: Any) -> None:
        with self._lock:
            self._subs.pop(ws, None)

    def subscribe(self, ws: Any, topics: list[str]) -> list[str]:
        valid = [t for t in (str(x).strip().lower() for x in topics) if t in VALID_TOPICS]
        with self._lock:
            cur = self._subs.setdefault(ws, set())
            cur.update(valid)
            return sorted(cur)

    def unsubscribe(self, ws: Any, topics: list[str]) -> list[str]:
        drop = {str(x).strip().lower() for x in topics}
        with self._lock:
            cur = self._subs.setdefault(ws, set())
            cur.difference_update(drop)
            return sorted(cur)

    async def broadcast(self, topic: str, payload: dict[str, Any]) -> int:
        frame = WSResponseFrame(type="event", topic=topic, payload=payload).model_dump()
        with self._lock:
            targets = [ws for ws, tset in self._subs.items() if "*" in tset or topic in tset]
        sent = 0
        for ws in targets:
            try:
                await ws.send_json(frame)
                sent += 1
            except Exception:
                self.unregister(ws)
        return sent
