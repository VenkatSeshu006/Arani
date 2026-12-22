"""Tests for DeveloperStageTracker greenfield fast-path."""

from __future__ import annotations

from core.workflow_evidence import DeveloperStageTracker


def test_greenfield_task_skips_nine_stage_workflow():
    prompt = (
        "Write a Python function fibonacci(n) that returns the nth Fibonacci number. "
        "Test with n=10 (should return 55). Create a test file and run it."
    )
    tracker = DeveloperStageTracker(prompt)

    assert tracker.is_greenfield is True
    assert tracker.required == ["implement", "test"]
    assert tracker.mutation_block_reasons() == []

    tracker.record_success("safe_write_file")
    tracker.record_success("run_pytest")
    assert tracker.missing() == []

    script_tracker = DeveloperStageTracker("Create a Python script that prints hello")
    assert script_tracker.is_greenfield is True


def test_non_greenfield_tasks_keep_full_workflow():
    api_tracker = DeveloperStageTracker("Implement a Python API feature")
    assert api_tracker.is_greenfield is False
    assert "test_design" in api_tracker.required

    calc_add_tracker = DeveloperStageTracker("Let's add multiplication capability to our calculator")
    assert calc_add_tracker.is_greenfield is False

    tracker = DeveloperStageTracker("Fix the bug in calculator.py")

    assert tracker.is_greenfield is False
    assert tracker.required == [
        "inspect",
        "locate",
        "plan",
        "diagnose",
        "test_design",
        "preview",
        "implement",
        "validate",
        "test",
        "final_review",
    ]
