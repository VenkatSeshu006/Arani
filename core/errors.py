"""Coded one-line user-facing error explainer with redacted detail formatting."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from core.safety import redact_secrets

MAX_LINE = 60

_NET = r"fetch failed|network|ENOTFOUND|EAI_AGAIN|ECONNRE(?:SET|FUSED)|ETIMEDOUT|socket hang up|timed? ?out|connection (?:refused|reset|closed)"
_DISK = r"ENOSPC|no space left|disk full"
_PERM = r"EACCES|EPERM|EROFS|permission denied|operation not permitted|read-only"

_AREAS: dict[str, dict[str, Any]] = {
    "sign-in": {
        "code": "E10",
        "unknown": "Sign-in did not work (E10). Try again.",
        "known": [
            ("E11", r"cancell?ed|AbortError", "Sign-in cancelled.", False),
            ("E12", r"invalid_grant", "{who} sign-in did not finish. Try again.", True),
            ("E19", _DISK, "Not enough disk space to sign in.", False),
            ("E1A", _NET, "Cannot reach {who}. Check your internet.", False),
        ],
    },
    "reply": {
        "code": "E20",
        "unknown": "Something went wrong (E20). Ask again.",
        "known": [
            ("E22", r"\b401\b|unauthori[sz]ed|invalid.{0,6}api.?key", "{who} login stopped working. Check your key.", False),
            ("E23", r"insufficient_quota|credit balance|billing|\b402\b", "Account is out of credit. Switch model.", False),
            ("E24", r"usage.?limit|quota|rate.?limit|\b429\b", "Hit this model's usage limit. Try another.", False),
            ("E25", r"context.{0,20}(?:length|window)|too many tokens|prompt is too long", "This chat got too long. Start a new one.", False),
            ("E26", r"model_not_found|no such model|does not exist", "That model is unavailable. Pick another.", False),
            ("E2A", r"failed to load model|unloaded|out of (?:video |device )?memory", "The model did not load. Check your runtime.", False),
            ("E27", r"overloaded|\b5(?:0[0234]|29)\b|service unavailable", "{who} is having trouble. Try again soon.", False),
            ("E28", _NET, "Cannot reach {who}. Check your connection.", False),
        ],
    },
    "key": {
        "code": "E30",
        "unknown": "That key did not save (E30). Try again.",
        "known": [
            ("E33", r"\b40[13]\b|unauthori[sz]ed|invalid.{0,6}key", "That key did not work. Copy it again.", False),
            ("E34", _DISK, "Not enough disk space to save the key.", False),
            ("E35", _PERM, "Could not save the key to disk.", True),
            ("E36", _NET, "Cannot verify the key. Check your internet.", False),
        ],
    },
    "update": {
        "code": "E40",
        "unknown": "Update did not work (E40). Try again.",
        "known": [
            ("E42", _DISK, "Not enough disk space for the update.", False),
            ("E43", _PERM, "Could not replace the app files.", True),
            ("E45", _NET, "Update download failed. Check your internet.", False),
        ],
    },
    "hearing": {
        "code": "E50",
        "unknown": "Could not hear that (E50). Try again.",
        "known": [
            ("E51", r"whisper|speech|model (?:missing|not found)", "Speech model did not load. Check setup.", True),
            ("E52", _NET, "Speech recognition lost connection.", False),
        ],
    },
    "screen": {
        "code": "E60",
        "unknown": "Screenshot did not work (E60). Try again.",
        "known": [
            ("E61", r"permission|denied|not authori[sz]ed", "Screen capture permission is needed.", False),
            ("E62", r"timed? ?out", "Screenshot took too long. Try again.", False),
        ],
    },
    "diagnostics": {
        "code": "E70",
        "unknown": "Diagnostics did not save (E70). Try again.",
        "known": [
            ("E71", _DISK, "Not enough disk space for diagnostics.", False),
            ("E72", _PERM, "Could not write the diagnostics file.", False),
        ],
    },
}


def explain(area: str, err: Any, *, who: str = "the AI") -> dict[str, Any]:
    """Turn a raw error into a short coded message suitable for the UI."""
    spec = _AREAS.get(area, _AREAS["reply"])
    raw = str(err or "unknown error")[:6000]
    safe_who = who if re.match(r"^[A-Za-z][\w .()-]{0,23}$", str(who or "")) else "the AI"

    for code, pattern, template, offer_copy in spec["known"]:
        if re.search(pattern, raw, re.IGNORECASE):
            text = template.format(who=safe_who)
            if len(text) > MAX_LINE:
                text = template.format(who="the AI")
            return {"code": code, "area": area, "text": text, "known": True, "copy": offer_copy, "raw": raw}

    return {"code": spec["code"], "area": area, "text": spec["unknown"], "known": False, "copy": True, "raw": raw}


def details_text(
    problem: dict[str, Any],
    *,
    version: str = "0.1.0",
    os_name: str = "",
    home: str | None = None,
    user: str | None = None,
) -> str:
    stamp = datetime.now(timezone.utc).isoformat()
    body = "\n".join([
        f"Arani error {problem.get('code', '?')} ({problem.get('area', '?')})",
        f"Version: {version}",
        f"OS: {os_name}",
        f"Time: {stamp}",
        f"Shown: {problem.get('text', '')}",
        "",
        str(problem.get("raw") or "unknown error")[:6000],
    ])
    return redact_secrets(body, home=home, user=user)
