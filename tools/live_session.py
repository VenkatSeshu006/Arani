"""Optional Gemini Live session state machine for Arani (default OFF).

Manages session state, resumption handles, barge-in interruption, and fails
closed when network access is disabled or no API key is configured.
"""

from __future__ import annotations

from typing import Any, Callable

LIVE_IN_RATE = 16000
LIVE_OUT_RATE = 24000


class LiveSession:
    def __init__(
        self,
        *,
        emit: Callable[[dict[str, Any]], None],
        allow_network: bool = False,
        api_key: str | None = None,
        model: str = "gemini-2.5-flash",
        voice: str = "Charon",
    ):
        self.emit = emit
        self.allow_network = allow_network
        self.api_key = api_key or ""
        self.model = model
        self.voice = voice
        self.state = "closed"
        self.resumption_handle: str | None = None

    def _set_state(self, new_state: str) -> None:
        if self.state != new_state:
            self.state = new_state
            self.emit({"type": "state", "state": new_state})

    def start(self) -> dict[str, Any]:
        """Fail-closed preflight check before opening a live two-way audio socket."""
        if not self.allow_network:
            self.emit({"type": "error", "reason": "network", "message": "Live voice requires security.allow_network: true."})
            return {"ok": False, "reason": "network"}
        if not self.api_key:
            self.emit({"type": "error", "reason": "key", "message": "No Gemini API key configured."})
            return {"ok": False, "reason": "key"}
        self._set_state("connecting")
        return {"ok": True, "state": self.state, "model": self.model, "in_rate": LIVE_IN_RATE, "out_rate": LIVE_OUT_RATE}

    def handle_server_event(self, event: dict[str, Any]) -> None:
        upd = event.get("sessionResumptionUpdate")
        if isinstance(upd, dict) and upd.get("resumable") and upd.get("newHandle"):
            self.resumption_handle = str(upd["newHandle"])
        sc = event.get("serverContent")
        if not isinstance(sc, dict):
            return
        if sc.get("interrupted"):
            self.emit({"type": "interrupted"})
            self._set_state("listening")
        if sc.get("turnComplete"):
            self._set_state("listening")

    def stop(self) -> None:
        self.resumption_handle = None
        self._set_state("closed")
