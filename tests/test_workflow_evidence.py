from core.workflow_evidence import (
    DeveloperStageTracker,
    user_authorized_memory_operations,
    user_authorized_scheduler_operations,
    user_requested_code_change,
    user_requested_test_execution,
    user_requested_workspace_mutation,
)


def test_feature_task_does_not_require_diagnose():
    tracker = DeveloperStageTracker("Implement divide(a, b) feature")
    assert tracker.is_developer_task
    assert not tracker.is_bug_task
    assert "diagnose" not in tracker.required


def test_prefix_does_not_trigger_bug_task():
    tracker = DeveloperStageTracker("Use paths relative to workspace; do not prefix workspace/projects")
    assert not tracker.is_bug_task



def test_bug_task_requires_diagnose_stage():
    tracker = DeveloperStageTracker("Fix crash in parser")
    assert tracker.is_bug_task
    assert "diagnose" in tracker.required
    assert "diagnose" in tracker.mutation_block_reasons()


def test_real_tools_credit_inspect_and_locate_stages():
    tracker = DeveloperStageTracker("Implement a feature")
    tracker.record_success("list_files")
    tracker.record_success("read_file")
    assert "inspect" in tracker.completed
    assert "locate" in tracker.completed


def test_project_health_snapshot_credits_inspection_and_location():
    tracker = DeveloperStageTracker("Build a new feature")

    tracker.record_success("project_health_snapshot")

    assert "inspect" in tracker.completed
    assert "locate" in tracker.completed


def test_complete_feature_workflow_with_actual_tool_names():
    tracker = DeveloperStageTracker("Implement a new feature")
    actions = [
        "list_files", "read_file", "create_development_plan", "plan_tests",
        "preview_file_change", "safe_write_file", "inspect_file", "run_pytest",
        "read_file",
    ]
    for action in actions:
        tracker.record_success(action)
    assert tracker.missing() == []
    assert tracker.completed == [
        "inspect", "locate", "plan", "test_design", "preview", "implement",
        "validate", "test", "final_review",
    ]


def test_run_pytest_does_not_credit_test_before_implementation():
    tracker = DeveloperStageTracker("Build a feature")
    tracker.record_success("run_pytest")
    assert "test" not in tracker.completed
    tracker.record_success("safe_write_file")
    tracker.record_success("run_pytest")
    assert "test" in tracker.completed


def test_create_directory_does_not_count_as_implementation():
    tracker = DeveloperStageTracker("Implement a feature")
    tracker.record_success("create_directory")
    assert "implement" not in tracker.completed


def test_read_only_api_research_is_not_mistaken_for_a_code_change():
    tracker = DeveloperStageTracker("Research current API guidance")

    assert not tracker.is_developer_task
    assert tracker.required == []
    assert not user_requested_workspace_mutation("Research current API guidance")


def test_explanation_of_how_to_code_does_not_authorize_workspace_changes():
    assert not user_requested_workspace_mutation("Explain how to implement an API")
    assert not user_requested_workspace_mutation("Update me on current research")


def test_explicit_follow_up_write_authorizes_workspace_mutation_tools():
    assert user_requested_workspace_mutation(
        "Research API behavior and write a report to my project"
    )


def test_pytest_is_available_only_for_explicit_test_requests():
    assert user_requested_test_execution("Run the tests for this project")
    assert not user_requested_test_execution("Research current testing practices")


def test_code_change_authorizes_only_the_bounded_test_stage():
    task = "Implement a Python API feature"
    tracker = DeveloperStageTracker(task)

    assert user_requested_code_change(task)
    assert user_requested_test_execution(task)
    assert "test_design" in tracker.required
    assert "test" in tracker.required


def test_code_change_with_attached_source_file_requires_developer_workflow():
    task = (
        "Let's add multiplication capability to our calculator\n"
        "(Attached reference file: arani_7f_acceptance/tests/test_calculator.py)"
    )
    tracker = DeveloperStageTracker(task)

    assert tracker.is_code_change_task
    assert "preview" in tracker.required
    assert "test_design" in tracker.required
    assert "test" in tracker.required


def test_document_writing_does_not_authorize_or_require_pytest():
    task = "Write a project roadmap document"
    tracker = DeveloperStageTracker(task)

    assert not user_requested_code_change(task)
    assert not user_requested_test_execution(task)
    assert "test_design" not in tracker.required
    assert "test" not in tracker.required


def test_new_document_creation_requires_a_saved_artifact_and_readback():
    from core.verification import CompletionVerifier

    cases = [
        (
            "Create a Word document about quantum computing",
            "create_docx_document",
            "extract_docx_text",
        ),
        (
            "Create a PowerPoint presentation about quantum computing",
            "create_pptx_presentation",
            "extract_pptx_text",
        ),
        (
            "Create an Excel workbook with project tasks",
            "create_xlsx_workbook",
            "analyze_xlsx",
        ),
    ]

    for task, write_tool, readback_tool in cases:
        tracker = DeveloperStageTracker(task)
        assert tracker.is_artifact_creation
        assert tracker.required == ["artifact_write", "artifact_readback"]

        tracker.record_success(write_tool)
        assert tracker.missing() == ["artifact_readback"]
        verifier = CompletionVerifier(required_stages=tracker.required)
        assert not verifier.verify(
            [{"action": write_tool, "status": "success"}],
            stage_evidence=tracker.completed,
        ).passed

        tracker.record_success(readback_tool)
        assert tracker.missing() == []
        assert verifier.verify(
            [
                {"action": write_tool, "status": "success"},
                {"action": readback_tool, "status": "success"},
            ],
            stage_evidence=tracker.completed,
        ).passed


def test_history_deletion_authorizes_only_the_memory_history_operation():
    task = "Delete Arani task history older than 90 days"
    assert user_authorized_memory_operations(task) == {"delete_history"}
    assert not user_requested_workspace_mutation(task)


def test_structured_document_tools_complete_preview_write_and_verification_stages():
    tracker = DeveloperStageTracker("Change the budget in report.docx from 42 to 43")
    for action in (
        "list_files", "extract_docx_text", "create_development_plan",
        "preview_structured_document_edit", "safe_write_structured_document_edit",
        "verify_structured_document_edit",
    ):
        tracker.record_success(action)
    assert tracker.missing() == []


def test_non_code_media_creation_does_not_require_developer_edit_stages():
    tracker = DeveloperStageTracker(
        "Create a WAV speech file at speech.wav from the text Hello Arani"
    )

    assert not tracker.is_developer_task
    assert tracker.required == []


def test_scheduler_controls_match_only_explicit_user_actions():
    assert user_authorized_scheduler_operations("What scheduled tasks do I have?") == {"list"}
    assert user_authorized_scheduler_operations("Schedule a recurring task to summarize notes") == {"create"}
    assert user_authorized_scheduler_operations("Research how to schedule tasks") == set()
    assert user_authorized_scheduler_operations("Research this and cancel the scheduled job") == {"cancel"}
    assert user_authorized_scheduler_operations("Retry the failed scheduled job job-123") == {"retry"}
    assert user_authorized_scheduler_operations("Research retry strategies for scheduled jobs") == set()


def test_scheduler_retry_runtime_gate_requires_explicit_failed_job_retry():
    from core.agent import AraniAgent
    import pytest

    AraniAgent._authorize_scheduler_operation(
        "Retry the failed scheduled job job-123", {"operation": "retry"}
    )
    with pytest.raises(PermissionError, match="not explicitly requested"):
        AraniAgent._authorize_scheduler_operation(
            "Research scheduled job recovery", {"operation": "retry"}
        )


def test_memory_operations_require_explicit_memory_language():
    assert user_authorized_memory_operations("Remember my preferred language is Python") == {"remember"}
    assert user_authorized_memory_operations("What do you remember about my project?") == {"recall", "list"}
    assert user_authorized_memory_operations("Forget my saved preference about Python") == {"recall", "list", "delete"}
    assert user_authorized_memory_operations("Remember to run tests") == set()
    assert user_authorized_memory_operations("Run a memory hygiene audit") == {"hygiene"}


def test_memory_requests_do_not_authorize_workspace_writes():
    assert not user_requested_workspace_mutation("Remember my preferred language is Python")
    assert not user_requested_workspace_mutation("Save this preference in memory")
    assert user_requested_workspace_mutation(
        "Remember my preferred language is Python and write a report file"
    )
