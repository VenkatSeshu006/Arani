"""Tolerant rubric-coverage parser and scorer (acceptance tests only)."""

from __future__ import annotations

import json
import re
from typing import Any, Iterable


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def parse_coverage(raw: str | dict | list, *, rubric_ids: Iterable[str] | None = None) -> dict[str, bool]:
    """Parse coverage output in any of 3 shapes:
    1. mapping `{id: bool}`
    2. list of covered ids `["id1", "id2"]`
    3. list of objects `[{"id": "id1", "covered": true}, ...]`
    Strips markdown code fences first. Raises ValueError on unknown shapes.
    """
    data: Any = raw
    if isinstance(raw, str):
        stripped = raw.strip()
        m = _FENCE_RE.match(stripped)
        if m:
            stripped = m.group(1).strip()
        try:
            data = json.loads(stripped)
        except ValueError as exc:
            raise ValueError(f"Coverage output is not valid JSON: {exc}") from None

    if isinstance(data, dict):
        if not all(isinstance(k, str) and isinstance(v, bool) for k, v in data.items()):
            raise ValueError("Coverage mapping must map string ids to booleans.")
        return dict(data)

    if isinstance(data, list):
        if all(isinstance(item, str) for item in data):
            covered_set = {item.strip() for item in data if item.strip()}
            ids = list(rubric_ids) if rubric_ids is not None else sorted(covered_set)
            return {rid: (rid in covered_set) for rid in ids}
        if all(isinstance(item, dict) and "id" in item and "covered" in item for item in data):
            result: dict[str, bool] = {}
            for item in data:
                if not isinstance(item["covered"], bool):
                    raise ValueError("Each object's 'covered' field must be a boolean.")
                result[str(item["id"]).strip()] = item["covered"]
            return result
        raise ValueError("Coverage list must contain either string ids or {id, covered} objects.")

    raise ValueError(f"Unsupported coverage shape: {type(data).__name__}.")


def score_coverage(raw: str | dict | list, rubric_ids: Iterable[str]) -> dict[str, Any]:
    """Compute all-pass status and fractional score without leaking rubric text in feedback."""
    expected = [str(rid).strip() for rid in rubric_ids if str(rid).strip()]
    if not expected:
        raise ValueError("rubric_ids must be non-empty.")
    try:
        parsed = parse_coverage(raw, rubric_ids=expected)
    except ValueError as exc:
        return {
            "passed": False,
            "score": 0.0,
            "covered": {rid: False for rid in expected},
            "feedback": f"Coverage response could not be parsed ({exc}). Re-check the evidence against the full request.",
        }
    covered_map = {rid: bool(parsed.get(rid, False)) for rid in expected}
    hits = sum(1 for v in covered_map.values() if v)
    score = round(hits / len(expected), 4)
    passed = hits == len(expected)
    feedback = (
        ""
        if passed
        else "Some required review aspects are not yet fully supported by recorded evidence. Address remaining gaps using source citations."
    )
    return {"passed": passed, "score": score, "covered": covered_map, "feedback": feedback}
