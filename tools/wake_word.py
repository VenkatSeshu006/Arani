"""Greeting-anchored fuzzy wake-word matcher for Arani."""

from __future__ import annotations

import re

DEFAULT_WAKE_NAME = "Arani"
_GREETINGS = frozenset({"hey", "hi", "hay", "heya", "hiya"})
_COMMON_WORDS = frozenset({
    "hello", "there", "okay", "yeah", "thanks", "sorry", "right", "what",
    "this", "that", "with", "have", "just", "like", "about", "would", "could",
    "really", "maybe", "guys", "everyone", "everybody", "buddy", "listen",
    "look", "siri", "alexa", "google",
})


def _edits(a: str, b: str) -> int:
    if not a or not b:
        return max(len(a), len(b))
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
        prev = cur
    return prev[-1]


def _tokens(text: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for m in re.finditer(r"[A-Za-z0-9'’]+", text):
        word = m.group(0).lower().replace("'", "").replace("\u2019", "")
        if word:
            out.append((word, m.start(), m.end()))
    return out


def clean_wake_name(raw: str | None) -> dict[str, object]:
    """Validate a custom wake word (4-20 letters, not an everyday word or rival assistant)."""
    t = re.sub(r"^(?:hey|hi)[\s,]+", "", str(raw or "").strip(), flags=re.IGNORECASE)
    if not t or t.lower() == DEFAULT_WAKE_NAME.lower():
        return {"ok": True, "name": ""}
    if re.search(r"\s", t):
        return {"ok": False, "why": "Just one word, please, like Nova."}
    if not t.isalpha():
        return {"ok": False, "why": "Letters only, please."}
    if len(t) < 4:
        return {"ok": False, "why": "At least 4 letters so it does not trigger by mistake."}
    if len(t) > 20:
        return {"ok": False, "why": "20 letters at most."}
    if t.lower() in _COMMON_WORDS:
        return {"ok": False, "why": f'"{t}" is too common and would trigger by mistake.'}
    return {"ok": True, "name": t[0].upper() + t[1:].lower()}


class WakeWord:
    def __init__(self, name: str = DEFAULT_WAKE_NAME):
        self.name = DEFAULT_WAKE_NAME
        self.set_name(name)

    def set_name(self, raw: str | None) -> bool:
        if raw is None or not str(raw).strip():
            self.name = DEFAULT_WAKE_NAME
            return True
        res = clean_wake_name(raw)
        if not res["ok"]:
            return False
        self.name = str(res["name"] or DEFAULT_WAKE_NAME)
        return True

    def _allowed_edits(self) -> int:
        n = len(self.name)
        if n >= 8:
            return 2
        if n >= 5:
            return 1
        return 0

    def _plausible(self, heard: str) -> bool:
        target = self.name.lower()
        return bool(heard) and heard[0] == target[0] and len(heard) + 1 >= len(target)

    def match_rest(self, text: str) -> str | None:
        """Return the spoken command after the wake phrase ('' if none yet), or None if no wake phrase."""
        toks = _tokens(text)
        target = self.name.lower()
        base_allowed = self._allowed_edits()
        for i in range(len(toks) - 1):
            w, start, end = toks[i]
            if w not in _GREETINGS:
                continue
            before = text[0 if i == 0 else toks[i - 1][2] : start]
            at_start = i <= 2 or any(ch in before for ch in ".?!")
            gap = text[end : toks[i + 1][1]]
            if not all(ch in " ," for ch in gap):
                continue
            candidates = [(toks[i + 1][0], toks[i + 1][2], base_allowed)]
            if i + 2 < len(toks):
                candidates.append((toks[i + 1][0] + toks[i + 2][0], toks[i + 2][2], base_allowed - 1))
            for heard, cand_end, allowed in candidates:
                if _edits(heard, target) <= allowed and self._plausible(heard) and at_start:
                    return text[cand_end:].lstrip(" ,.!?:;-").strip()
        return None
