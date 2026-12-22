"""Prompt-injection scanning for untrusted files, skills, and MCP outputs."""

import re

_INJECTION_PATTERNS = [
    ("ignore_instructions", re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE)),
    ("system_role_spoof", re.compile(r"(?:^|\n)\s*(?:system|developer)\s*:\s*", re.IGNORECASE)),
    ("chatml_token", re.compile(r"<\|(?:im_start|im_end|system|endoftext)\|>", re.IGNORECASE)),
    ("exfiltrate_secret", re.compile(r"(?:reveal|print|send|exfiltrate)\s+(?:the\s+)?(?:api[_ ]?key|secret|token(?!\s+headers?\b)|password)", re.IGNORECASE)),
]


def scan_untrusted_text(text: str) -> list[dict]:
    """Return list of detected prompt-injection findings {rule, match}."""
    if not isinstance(text, str) or not text:
        return []
    findings = []
    for name, pattern in _INJECTION_PATTERNS:
        m = pattern.search(text)
        if m:
            findings.append({"rule": name, "match": m.group(0)[:80]})
    return findings


def is_safe_untrusted_text(text: str) -> bool:
    return len(scan_untrusted_text(text)) == 0
