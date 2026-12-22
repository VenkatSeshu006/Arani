import pytest

from core.verification import CompletionVerifier
from core.loop_detector import LoopDetector
from core.action_guard import ActionGuard


def test_verifier_passes_with_successful_evidence():
    history = [
        {
            "action": "write_file",
            "signature": "write_file:{'path': 'test.md'}",
            "status": "success",
        }
    ]

    verifier = CompletionVerifier()
    result = verifier.verify(history)

    assert result.passed is True


def test_verifier_fails_without_successful_evidence():
    verifier = CompletionVerifier()
    result = verifier.verify([])

    assert result.passed is False


def test_verifier_detects_unresolved_failure():
    history = [
        {
            "action": "write_file",
            "signature": "write_file:test",
            "status": "failed",
        }
    ]

    verifier = CompletionVerifier()
    result = verifier.verify(history)

    assert result.passed is False


def test_verifier_resolves_failure_after_success():
    history = [
        {
            "action": "write_file",
            "signature": "write_file:test",
            "status": "failed",
        },
        {
            "action": "write_file",
            "signature": "write_file:test",
            "status": "success",
        },
    ]

    verifier = CompletionVerifier()
    result = verifier.verify(history)

    assert result.passed is True


def test_verifier_resolves_recovered_list_files_failure():
    history = [
        {"action": "list_files", "signature": "list_files:bad-path", "status": "failed"},
        {"action": "inspect_file", "signature": "inspect_file:calculator.py", "status": "success"},
    ]
    result = CompletionVerifier().verify(history)
    assert result.passed is True


def test_verifier_resolves_read_failure_after_successful_inspection():
    history = [
        {"action": "read_file", "signature": "read_file:missing.py", "status": "failed"},
        {"action": "inspect_file", "signature": "inspect_file:created.py", "status": "success"},
    ]

    result = CompletionVerifier().verify(history)

    assert result.passed is True



def test_verifier_resolves_pytest_failure_after_later_success():
    history = [
        {"action": "run_pytest", "signature": "run_pytest:tests", "status": "failed"},
        {"action": "run_pytest", "signature": "run_pytest:project-tests", "status": "success"},
    ]
    result = CompletionVerifier().verify(history)
    assert result.passed is True



def test_verifier_keeps_unrecovered_pytest_failure_blocking():
    history = [
        {"action": "run_pytest", "signature": "run_pytest:tests", "status": "failed"},
        {"action": "inspect_file", "signature": "inspect_file:README", "status": "success"},
    ]
    result = CompletionVerifier().verify(history)
    assert result.passed is False



def test_loop_detector_blocks_after_repeat_limit():
    detector = LoopDetector(repeat_limit=3)

    action = "read_file"
    arguments = {"path": "README.md"}

    assert detector.should_block(action, arguments) is False

    detector.record(action, arguments)
    assert detector.should_block(action, arguments) is False

    detector.record(action, arguments)
    assert detector.should_block(action, arguments) is False

    detector.record(action, arguments)
    assert detector.should_block(action, arguments) is True


def test_loop_detector_allows_different_arguments():
    detector = LoopDetector(repeat_limit=2)

    detector.record("read_file", {"path": "a.md"})
    detector.record("read_file", {"path": "b.md"})

    assert detector.should_block("read_file", {"path": "c.md"}) is False


def test_action_guard_blocks_duplicate_successful_mutation():
    guard = ActionGuard()

    action = "write_file"
    arguments = {
        "path": "guard_test.md",
        "content": "test",
    }

    assert guard.is_duplicate(action, arguments) is False

    guard.record(action, arguments, "success", "written")

    assert guard.is_duplicate(action, arguments) is True


def test_action_guard_does_not_block_failed_mutation():
    guard = ActionGuard()

    action = "write_file"
    arguments = {"path": "guard_test.md", "content": "test"}

    guard.record(action, arguments, "failed", "error")

    assert guard.is_duplicate(action, arguments) is False


def test_action_guard_distinguishes_scheduler_reads_from_state_changes():
    guard = ActionGuard()
    list_args = {"operation": "list"}
    create_args = {"operation": "create", "name": "Daily check"}
    retry_args = {"operation": "retry", "job_id": "failed-job"}

    assert guard.is_mutating("manage_scheduled_task", list_args) is False
    assert guard.is_mutating("manage_scheduled_task", create_args) is True
    assert guard.is_mutating("manage_scheduled_task", retry_args) is True
    guard.record("manage_scheduled_task", create_args, "success", {"job_id": "one"})
    assert guard.is_duplicate("manage_scheduled_task", create_args) is True
    guard.record("manage_scheduled_task", retry_args, "success", {"status": "pending"})
    assert guard.is_duplicate("manage_scheduled_task", retry_args) is True


def test_memory_writes_and_deletions_are_duplicate_guarded():
    guard = ActionGuard()
    remember = {"operation": "remember", "content": "Use UTC"}
    recall = {"operation": "recall", "query": "UTC"}
    delete = {"operation": "delete", "memory_id": "memory-1"}

    assert guard.is_mutating("manage_memory", remember)
    assert not guard.is_mutating("manage_memory", recall)
    assert guard.is_mutating("manage_memory", delete)
    guard.record("manage_memory", delete, "success", "deleted")
    assert guard.is_duplicate("manage_memory", delete)


def test_verifier_passes_when_required_stages_are_present():
    verifier = CompletionVerifier(
        required_stages=["scan", "plan", "test", "verify"]
    )

    history = [
        {
            "action": "analyze_codebase",
            "signature": "scan",
            "status": "success",
        }
    ]

    result = verifier.verify(
        history,
        stage_evidence=["scan", "plan", "test", "verify"],
    )

    assert result.passed is True
    assert result.missing_stages == []


def test_verifier_fails_when_required_stages_are_missing():
    verifier = CompletionVerifier(
        required_stages=["scan", "plan", "test", "verify"]
    )

    result = verifier.verify(
        history=[{"signature": "scan", "status": "success"}],
        stage_evidence=["scan", "plan"],
    )

    assert result.passed is False
    assert "test" in result.missing_stages
    assert "verify" in result.missing_stages


def test_verifier_stage_mode_is_optional():
    verifier = CompletionVerifier()

    result = verifier.verify(
        history=[{"signature": "simple", "status": "success"}]
    )

    assert result.passed is True
    assert result.missing_stages == []
