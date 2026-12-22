import sqlite3

import pytest

from core.workflow_lessons import WorkflowLessonStore
from core.workflow_evidence import user_authorized_workflow_lesson_operations


def _report(action: str, task: str) -> dict:
    return {
        "task": task,
        "verification": {
            "records": [
                {
                    "action": action,
                    "status": "needs_review",
                    "checks": {"explicit_validation": False},
                }
            ]
        },
    }


def test_workflow_lessons_record_only_generic_evaluator_categories(tmp_path):
    database = tmp_path / "lessons.sqlite3"
    store = WorkflowLessonStore(database, project_root=tmp_path)

    assert store.observe_report(_report("write", "private document request")) == ["artifact-readback"]
    assert store.observe_report(_report("write", "another private request")) == ["artifact-readback"]
    assert store.observe_report(_report("write", "duplicate category in one report")) == ["artifact-readback"]
    assert store.list_candidates()[0]["observations"] == 3

    with sqlite3.connect(database) as connection:
        stored_values = " ".join(
            str(value)
            for row in connection.execute("SELECT * FROM workflow_lesson_candidates").fetchall()
            for value in row
        )
        observation_values = " ".join(
            str(value)
            for row in connection.execute("SELECT * FROM workflow_lesson_observations").fetchall()
            for value in row
        )
    assert "private" not in stored_values
    assert "private" not in observation_values
    assert "duplicate category" not in observation_values


def test_workflow_lesson_promotion_requires_consent_and_regression_gate(tmp_path, monkeypatch):
    store = WorkflowLessonStore(tmp_path / "lessons.sqlite3", project_root=tmp_path)
    store.observe_report(_report("implementation", "private task one"))
    store.observe_report(_report("implementation", "private task two"))
    regression_runs = []
    monkeypatch.setattr(store, "_run_regression_suite", lambda: regression_runs.append(True))

    with pytest.raises(PermissionError, match="explicit user approval"):
        store.promote("code-test-evidence")

    promoted = store.promote("code-test-evidence", approved=True)

    assert regression_runs == [True]
    assert promoted["status"] == "promoted"
    assert "user preferences" not in store.guidance()
    assert "run the smallest relevant tests" in store.guidance()


def test_workflow_lesson_promotion_requires_repeated_evaluator_outcomes(tmp_path):
    store = WorkflowLessonStore(tmp_path / "lessons.sqlite3", project_root=tmp_path)
    store.observe_report(_report("research", "private task"))

    with pytest.raises(ValueError, match="at least two tasks"):
        store.promote("research-source-grounding", approved=True)


def test_explicit_corrections_are_generalized_without_storing_the_correction(tmp_path):
    database = tmp_path / "lessons.sqlite3"
    store = WorkflowLessonStore(database, project_root=tmp_path)

    with pytest.raises(PermissionError, match="explicitly marks it as general"):
        store.record_explicit_correction("artifact-readback")

    store.record_explicit_correction(
        "artifact-readback",
        explicitly_generalized=True,
    )
    with sqlite3.connect(database) as connection:
        stored_columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(workflow_lesson_candidates)")
        }

    assert store.list_candidates()[0]["observations"] == 1
    assert stored_columns == {"category", "observations", "status", "updated_at"}


def test_recording_a_lesson_requires_general_workflow_language():
    assert user_authorized_workflow_lesson_operations(
        "Save this as a general workflow lesson"
    ) == {"record_correction"}
    assert user_authorized_workflow_lesson_operations(
        "Don't repeat this mistake in this conversation"
    ) == set()


def test_failed_regression_suite_does_not_promote_lesson(tmp_path, monkeypatch):
    store = WorkflowLessonStore(tmp_path / "lessons.sqlite3", project_root=tmp_path)
    store.observe_report(_report("research", "private task one"))
    store.observe_report(_report("research", "private task two"))

    def fail_regression():
        raise RuntimeError("regression failure")

    monkeypatch.setattr(store, "_run_regression_suite", fail_regression)

    with pytest.raises(RuntimeError, match="regression failure"):
        store.promote("research-source-grounding", approved=True)

    assert store.list_candidates()[0]["status"] == "candidate"
    assert store.guidance() == ""
