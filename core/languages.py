"""Closed safe language catalog and on-demand language switching for Arani.

Adapted from Jiwa app/languages.js (MIT). Hindi/Hinglish special-casing omitted;
any supported ISO language can be requested on demand while keeping tool names,
parameters, app IDs, and shortcut keys unchanged.
"""

from __future__ import annotations

import re

WHISPER_CODES: frozenset[str] = frozenset(
    """af am ar as az ba be bg bn bo br bs ca cs cy da de el en es et eu fa fi fr gl
    gu ha haw he hi hr ht hu hy id is it ja jw ka kk km kn ko la lb ln lo lt lv
    mg mi mk ml mn mr ms mt my ne nl nn no oc pa pl ps pt ro ru sa sd si sk sl
    sn so sq sr su sv sw ta te tg th tk tl tr tt uk ur uz vi yi yo zh fo""".split()
)

DISPLAY_NAMES: dict[str, str] = {
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "pt-BR": "Portuguese (Brazil)",
    "pt-PT": "Portuguese (Portugal)",
    "nl": "Dutch",
    "ru": "Russian",
    "ar": "Arabic",
    "he": "Hebrew",
    "tr": "Turkish",
    "pl": "Polish",
    "uk": "Ukrainian",
    "sv": "Swedish",
    "no": "Norwegian",
    "da": "Danish",
    "fi": "Finnish",
    "el": "Greek",
    "cs": "Czech",
    "ro": "Romanian",
    "hu": "Hungarian",
    "id": "Indonesian",
    "ms": "Malay",
    "th": "Thai",
    "vi": "Vietnamese",
    "ja": "Japanese",
    "ko": "Korean",
    "zh": "Chinese",
    "zh-Hans": "Simplified Chinese",
    "zh-Hant": "Traditional Chinese",
    "ta": "Tamil",
    "te": "Telugu",
    "kn": "Kannada",
    "ml": "Malayalam",
    "mr": "Marathi",
    "bn": "Bengali",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "ur": "Urdu",
    "fa": "Persian",
    "sw": "Swahili",
}

_ALIASES = {"fil": "tl", "jv": "jw", "nb": "no"}
_SUPPORTED: frozenset[str] = WHISPER_CODES | frozenset(DISPLAY_NAMES)
_NAME_TO_CODE: dict[str, str] = {name.lower(): code for code, name in DISPLAY_NAMES.items()}
_NAME_TO_CODE["chinese"] = "zh"
_NAME_TO_CODE["simplified chinese"] = "zh-Hans"
_NAME_TO_CODE["traditional chinese"] = "zh-Hant"

_SWITCH_RE = re.compile(
    r"\b(?:switch\s+to|speak\s+in|reply\s+in|respond\s+in|talk\s+in|answer\s+in|use\s+language)\s+"
    r"(?P<lang>[a-zA-Z][a-zA-Z -]{1,24})\b",
    re.IGNORECASE,
)


def language_code(value: str | None) -> str:
    """Return a validated language code from the closed allowlist, or 'auto'."""
    raw = str(value or "").strip()
    if raw in _SUPPORTED:
        return raw
    low = raw.lower()
    if low in _SUPPORTED:
        return low
    if low in _NAME_TO_CODE:
        return _NAME_TO_CODE[low]
    return "auto"


def language_name(code: str) -> str:
    valid = language_code(code)
    if valid == "auto":
        return "auto"
    return DISPLAY_NAMES.get(valid, DISPLAY_NAMES.get(valid.split("-")[0], valid))


def whisper_language(value: str | None) -> str | None:
    """Return the Whisper language token for `value`, 'auto', or None if unsupported."""
    valid = language_code(value)
    if valid == "auto":
        return "auto"
    base = valid.split("-")[0]
    token = _ALIASES.get(base, base)
    return token if token in WHISPER_CODES else None


def language_instructions(value: str | None = "auto") -> str:
    """Return safe, closed-allowlist reply-language instructions for system prompts."""
    valid = language_code(value)
    if valid == "auto":
        rule = "Reply in the language of the latest spoken or typed request, regardless of the screen language."
    else:
        lang = language_name(valid)
        rule = f"Expect spoken and typed requests in {lang} and reply in {lang}."
    return (
        f"{rule} Honor explicit language requests. "
        "Preserve literal text, names, and UI labels. "
        "Keep tool names, parameters, app IDs, and shortcut keys unchanged."
    )


def detect_language_switch(text: str | None) -> str | None:
    """Detect an explicit request like 'switch to Spanish' and return the validated code."""
    m = _SWITCH_RE.search(str(text or ""))
    if not m:
        return None
    candidate = m.group("lang").strip().lower()
    if candidate in _NAME_TO_CODE:
        return _NAME_TO_CODE[candidate]
    if candidate in _SUPPORTED:
        return candidate
    return None
