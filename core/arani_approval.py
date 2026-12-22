"""Approval details for protected Arani-source mutations."""

from difflib import unified_diff
from pathlib import Path
from typing import Any, Callable


def build_arani_upgrade_approval_details(
    action: str,
    target: Path,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    proposed = arguments.get("content", arguments.get("proposed_content"))
    if action in {"safe_write_file", "safe_write_arani_source"} and isinstance(proposed, str):
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        diff = "".join(unified_diff(
            current.splitlines(keepends=True),
            proposed.splitlines(keepends=True),
            fromfile=f"a/{target.name}",
            tofile=f"b/{target.name}",
        )) or "No content changes detected."
    else:
        diff = f"Requested action: {action}\nTarget: {target}"

    validation = arguments.get("_candidate_validation")
    test_result = validation.get("result") if isinstance(validation, dict) else None
    if isinstance(test_result, dict):
        status = "PASSED" if test_result.get("success") else "FAILED"
        diff += (
            f"\n\nCandidate test validation: {status}\n"
            f"Target: {test_result.get('test_path', 'tests')}\n"
            f"Candidate: {test_result.get('candidate_sha256', '')}"
        )

    return {
        "task": f"Modify protected Arani source: {target}",
        "target": str(target),
        "action": action,
        "diff": diff,
        "items": [{
            "category": "arani_self_modification",
            "description": f"Review the proposed change to {target.name}.",
        }],
    }


def make_arani_upgrade_approval_callback(
    broker: Callable[[str, dict[str, Any]], bool],
) -> Callable[[str, Path, dict[str, Any]], bool]:
    def request_approval(action: str, target: Path, arguments: dict[str, Any]) -> bool:
        details = build_arani_upgrade_approval_details(action, target, arguments)
        return broker("arani_source_change", details)

    return request_approval
