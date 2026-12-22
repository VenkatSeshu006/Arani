"""Core dataclasses and run statuses for verified work."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class RunStatus(str, Enum):
    ANSWERED = "answered"
    NEEDS_INPUT = "needs_input"
    AWAITING_SIGNOFF = "awaiting_signoff"
    PAUSED = "paused"
    ESCALATED = "escalated"
    NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True)
class Fact:
    fact_id: str          # "F1", "F2", ... assigned by the ledger
    doc: str              # path relative to the case folder
    page: int | None      # 1-based page number, None for unpaged text
    quote: str            # verbatim text, max 400 chars
    confidential: bool = False


@dataclass(frozen=True)
class Problem:
    code: str             # e.g. "uncited_claim", "unknown_fact_id"
    message: str          # safe to show the model


@dataclass
class CheckResult:
    ok: bool
    problems: list[Problem] = field(default_factory=list)
