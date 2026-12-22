"""Tests for rubric judge parser and case workspace isolation (Phases 6 & 7)."""

from __future__ import annotations

import json
import pytest

from core.verification.judge import parse_coverage, score_coverage
from core.verification.workspace import prepare_case_workspace


def test_parse_coverage_all_shapes_fenced_and_garbage():
    assert parse_coverage({"a": True, "b": False}) == {"a": True, "b": False}
    assert parse_coverage(["a"], rubric_ids=["a", "b"]) == {"a": True, "b": False}
    assert parse_coverage([{"id": "a", "covered": True}, {"id": "b", "covered": False}]) == {"a": True, "b": False}
    assert parse_coverage('```json\n{"a": true, "b": false}\n```') == {"a": True, "b": False}

    with pytest.raises(ValueError):
        parse_coverage("not json at all")
    with pytest.raises(ValueError):
        parse_coverage(123)

    scored = score_coverage('```json\n["secret_rubric_one"]\n```', ["secret_rubric_one", "secret_rubric_two"])
    assert scored["passed"] is False
    assert scored["score"] == 0.5
    assert "secret_rubric_two" not in scored["feedback"]
    assert "secret_rubric_one" not in scored["feedback"]

    garbage = score_coverage("???garbage???", ["r1", "r2"])
    assert garbage["passed"] is False and garbage["score"] == 0.0


def test_case_workspace_copy_isolation_scan_detection_and_escape(tmp_path):
    root = tmp_path / "cases"
    case = root / "alpha"
    case.mkdir(parents=True)
    orig = case / "note.txt"
    orig.write_text("Original text.", encoding="utf-8")

    task_ws = tmp_path / "task"
    res = prepare_case_workspace("alpha", root, task_ws)
    assert res["status"] == "ready"
    assert res["copied"] == ["note.txt"]
    assert orig.read_text(encoding="utf-8") == "Original text."

    # Image file triggers needs_input ("unsupported scan")
    (case / "scan.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    res_scan = prepare_case_workspace("alpha", root, task_ws)
    assert res_scan["status"] == "needs_input"
    assert "unsupported scan" in res_scan["reason"]

    # Path escape rejected
    with pytest.raises(ValueError):
        prepare_case_workspace("../outside", root, task_ws)
