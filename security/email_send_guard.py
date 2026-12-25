"""Verified email draft confirmation gate and double-send replay lock.

Adapted from Jiwa app/controls/email.js (MIT). English-clean.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

CONFIRMATION_MS = 15_000
_ADDRESS_RE = re.compile(r"^[a-z0-9._%+'-]+@[a-z0-9.-]+\.[a-z]{2,}$", re.IGNORECASE)
_TOKEN_RE = re.compile(r"^[0-9a-f]{64}$")
_SEND_BTN_RE = re.compile(r"^Send(?: \((?:Ctrl-Enter|Ctrl\+Enter)\))?$")


def _clean_phrase(text: str | None) -> str:
    s = unicodedata.normalize("NFKC", str(text or "")).lower().strip()
    s = re.sub(r"[.!]+$", "", s)
    return re.sub(r"[, ]+", " ", s)


def email_request(text: str | None) -> bool:
    """Whole-utterance match only — no extra instructions can ride along."""
    return bool(re.fullmatch(r"(?:(?:arani|please) )?send (?:this |the |that )?(?:email|e-mail|mail)(?: please)?", _clean_phrase(text)))


def email_answer(text: str | None) -> bool:
    return email_request(text) or bool(re.fullmatch(r"(?:yes )?send it", _clean_phrase(text)))


def _has_control_or_bidi(text: str) -> bool:
    return any(unicodedata.category(ch) in {"Cc", "Cf"} for ch in text)


def verified_draft(draft: dict[str, Any] | None) -> bool:
    """Validate draft identity tokens, sender, recipients, subject, and Send control."""
    if not isinstance(draft, dict):
        return False
    for key in ("window", "identity", "fingerprint"):
        if not _TOKEN_RE.match(str(draft.get(key) or "")):
            return False
    ctrl = draft.get("control")
    if not isinstance(ctrl, dict) or not _TOKEN_RE.match(str(ctrl.get("id") or "")):
        return False
    if ctrl.get("role") != "button":
        return False
    btn_name = str(ctrl.get("name") or "").replace("\u202a", "").replace("\u202c", "")
    if not _SEND_BTN_RE.match(btn_name):
        return False
    if not _ADDRESS_RE.match(str(draft.get("sender") or "")):
        return False
    recipients = draft.get("recipients")
    if not isinstance(recipients, list) or not recipients or not all(_ADDRESS_RE.match(str(r)) for r in recipients):
        return False
    subject = draft.get("subject")
    if not isinstance(subject, str) or len(subject) >= 300 or _has_control_or_bidi(subject):
        return False
    return True


def same_draft(a: dict[str, Any] | None, b: dict[str, Any] | None) -> bool:
    if not verified_draft(a) or not verified_draft(b):
        return False
    assert a is not None and b is not None
    if any(a[k] != b[k] for k in ("window", "identity", "fingerprint", "sender", "subject")):
        return False
    if any(a["control"].get(k) != b["control"].get(k) for k in ("id", "name", "x", "y", "width", "height")):
        return False
    return a["recipients"] == b["recipients"]


class SentDrafts:
    """Claim opaque draft IDs BEFORE clicking Send so a lost ACK cannot double-send."""

    def __init__(self, max_size: int = 128) -> None:
        self._max_size = max_size
        self._used: list[str] = []
        self._set: set[str] = set()

    def has(self, draft: dict[str, Any]) -> bool:
        return draft.get("identity") in self._set or draft.get("fingerprint") in self._set

    def claim(self, draft: dict[str, Any]) -> None:
        if not verified_draft(draft) or self.has(draft):
            raise ValueError("This draft may already have been sent. Check Sent before trying again.")
        for key in (draft["identity"], draft["fingerprint"]):
            if key not in self._set:
                self._set.add(key)
                self._used.append(key)
        while len(self._used) > self._max_size:
            self._set.discard(self._used.pop(0))
