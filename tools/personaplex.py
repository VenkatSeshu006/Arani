"""Optional NVIDIA PersonaPlex (Moshi/Mimi) full-duplex client adapter.

PersonaPlex 7B requires a Linux host with ~17 GB VRAM (FP16) or ~6-10 GB quantized
and `python -m moshi.server` (default port 8998). This adapter bridges Arani's
local WebSocket clients to a configured remote/self-hosted PersonaPlex endpoint
and fails closed when network access is disabled or no endpoint URL is configured.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlencode, urlparse, urlunparse

MSG_HANDSHAKE = 0x00
MSG_AUDIO = 0x01
MSG_TEXT = 0x02

DEFAULT_PERSONAPLEX_VOICE = "NATF2.pt"
DEFAULT_PERSONAPLEX_PROMPT = (
    "You are Arani, a concise, helpful multilingual personal AI assistant. "
    "Adapt naturally to the user's spoken language and keep replies brief."
)
PERSONAPLEX_VOICES = (
    "NATF0.pt", "NATF1.pt", "NATF2.pt", "NATF3.pt",
    "NATM0.pt", "NATM1.pt", "NATM2.pt", "NATM3.pt",
    "VARF0.pt", "VARF1.pt", "VARF2.pt", "VARF3.pt", "VARF4.pt",
    "VARM0.pt", "VARM1.pt", "VARM2.pt", "VARM3.pt", "VARM4.pt",
)


def personaplex_status(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Report PersonaPlex readiness without exposing any API key."""
    cfg = config if isinstance(config, dict) else {}
    sec = cfg.get("security") if isinstance(cfg.get("security"), dict) else {}
    pp = cfg.get("personaplex") if isinstance(cfg.get("personaplex"), dict) else {}

    allow_net = sec.get("allow_network", False) is True
    url = str(os.environ.get("PERSONAPLEX_URL") or pp.get("url") or "").strip()
    has_key = bool(os.environ.get("PERSONAPLEX_API_KEY", "").strip())
    voice_prompt = str(pp.get("voice_prompt") or DEFAULT_PERSONAPLEX_VOICE).strip()
    text_prompt = str(pp.get("text_prompt") or DEFAULT_PERSONAPLEX_PROMPT).strip()
    verify_tls = pp.get("verify_tls", True) is not False

    return {
        "available": allow_net and bool(url),
        "allow_network": allow_net,
        "configured": bool(url),
        "url": url,
        "has_key": has_key,
        "voice_prompt": voice_prompt,
        "text_prompt": text_prompt,
        "verify_tls": verify_tls,
        "voices": list(PERSONAPLEX_VOICES),
        "sample_rate": 24000,
    }


def build_personaplex_ws_url(
    base_url: str,
    *,
    voice_prompt: str = DEFAULT_PERSONAPLEX_VOICE,
    text_prompt: str = DEFAULT_PERSONAPLEX_PROMPT,
    api_key: str | None = None,
) -> str:
    """Convert an http(s)/ws(s) PersonaPlex server URL into its `/api/chat` WebSocket URL."""
    parsed = urlparse(base_url.strip())
    if parsed.scheme not in {"http", "https", "ws", "wss"} or not parsed.netloc:
        raise ValueError("PersonaPlex URL must be a valid http(s) or ws(s) URL.")
    scheme = {"http": "ws", "https": "wss"}.get(parsed.scheme, parsed.scheme)
    path = parsed.path.rstrip("/")
    if not path.endswith("/api/chat"):
        path = f"{path}/api/chat"
    params: dict[str, str] = {
        "voice_prompt": voice_prompt or DEFAULT_PERSONAPLEX_VOICE,
        "text_prompt": text_prompt or DEFAULT_PERSONAPLEX_PROMPT,
    }
    if api_key:
        params["api_key"] = api_key
    return urlunparse((scheme, parsed.netloc, path, "", urlencode(params), ""))


def encode_frame(kind: int, payload: bytes = b"") -> bytes:
    """Encode a Moshi/PersonaPlex binary WebSocket frame (1-byte kind prefix + payload)."""
    return bytes([kind & 0xFF]) + payload


def decode_frame(raw: bytes | bytearray) -> tuple[int, bytes] | None:
    """Decode a Moshi/PersonaPlex binary WebSocket frame into (kind, payload)."""
    if not raw:
        return None
    return raw[0], bytes(raw[1:])
