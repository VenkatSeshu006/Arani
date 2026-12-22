"""Verified work package — evidence-gated deliverables, pause/resume, and sign-off."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from core.verification.types import CheckResult, Fact, Problem, RunStatus
from core.verification.ledger import FactLedger
from core.verification.source_check import check_quote_in_source, extract_source_pages, normalize_for_match, resolve_case_path
from core.verification.result_check import check_result, result_problem
from core.verification.judge import parse_coverage, score_coverage
from core.verification.workspace import prepare_case_workspace, SUPPORTED_CASE_SUFFIXES

# Preserve compatibility with the legacy sibling module core/verification.py.
_LEGACY_PATH = Path(__file__).resolve().parents[1] / "verification.py"
_spec = importlib.util.spec_from_file_location("core._legacy_verification", _LEGACY_PATH)
assert _spec is not None and _spec.loader is not None
_legacy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_legacy)
CompletionVerifier = _legacy.CompletionVerifier
VerificationResult = _legacy.VerificationResult

__all__ = [
    "CheckResult",
    "CompletionVerifier",
    "Fact",
    "FactLedger",
    "Problem",
    "RunStatus",
    "SUPPORTED_CASE_SUFFIXES",
    "VerificationResult",
    "check_quote_in_source",
    "check_result",
    "result_problem",
    "extract_source_pages",
    "normalize_for_match",
    "parse_coverage",
    "prepare_case_workspace",
    "resolve_case_path",
    "score_coverage",
]
