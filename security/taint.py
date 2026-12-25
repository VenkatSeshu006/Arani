"""Information-flow taint tracking and tool sink exfiltration policy.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class TaintLabel(str, Enum):
    PII = "pii"
    SECRET = "secret"
    USER_PRIVATE = "user_private"
    EXTERNAL = "external"


@dataclass(frozen=True)
class TaintSet:
    labels: frozenset[TaintLabel] = field(default_factory=frozenset)

    def union(self, other: "TaintSet") -> "TaintSet":
        return TaintSet(labels=self.labels | other.labels)

    def has(self, label: TaintLabel) -> bool:
        return label in self.labels

    def __bool__(self) -> bool:
        return bool(self.labels)

    @classmethod
    def from_labels(cls, *labels: TaintLabel) -> "TaintSet":
        return cls(labels=frozenset(labels))


SINK_POLICY: dict[str, set[TaintLabel]] = {
    "web_search": {TaintLabel.PII, TaintLabel.SECRET},
    "http_request": {TaintLabel.PII, TaintLabel.SECRET},
    "fetch_webpage": {TaintLabel.PII, TaintLabel.SECRET},
    "channel_send": {TaintLabel.SECRET},
    "email_send": {TaintLabel.SECRET},
    "execute_workspace_python": {TaintLabel.SECRET},
    "code_interpreter": {TaintLabel.SECRET},
    "safe_write_file": {TaintLabel.SECRET},
    "write_file": {TaintLabel.SECRET},
}

_PII_PATTERNS = (
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
    re.compile(r"\b\+?1?\s*\(?[2-9]\d{2}\)?\s*[-.\s]?\d{3}\s*[-.\s]?\d{4}\b"),
)

_SECRET_PATTERNS = (
    re.compile(r"(?:sk|pk|api)[_-][a-zA-Z0-9_-]{20,}"),
    re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{36,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |DSA )?PRIVATE KEY-----"),
    re.compile(r"(?:bearer|token|password|secret|key)\s*[=:]\s*\S{8,}", re.IGNORECASE),
)


def auto_detect_taint(text: str) -> TaintSet:
    s = str(text or "")
    labels: set[TaintLabel] = set()
    if any(p.search(s) for p in _PII_PATTERNS):
        labels.add(TaintLabel.PII)
    if any(p.search(s) for p in _SECRET_PATTERNS):
        labels.add(TaintLabel.SECRET)
    return TaintSet(labels=frozenset(labels))


def check_taint(tool_name: str, taint: TaintSet) -> str | None:
    forbidden = SINK_POLICY.get(tool_name)
    if not forbidden:
        return None
    violations = taint.labels & forbidden
    if violations:
        names = ", ".join(sorted(v.value for v in violations))
        return f"Data with labels [{names}] cannot be sent to '{tool_name}'."
    return None


def declassify(taint: TaintSet, remove: TaintLabel, reason: str) -> TaintSet:
    """Remove a taint label with an explicit audit reason."""
    _ = reason
    return TaintSet(labels=taint.labels - {remove})
