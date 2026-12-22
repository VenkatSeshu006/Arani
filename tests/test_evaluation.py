from core.evaluation import TaskEvaluator


def test_placeholder_output_needs_review():
    result = TaskEvaluator().evaluate(
        task="Implement feature",
        output={"status": "not_implemented"},
    )
    assert result.status == "needs_review"


def test_execution_failure_fails_evaluation():
    result = TaskEvaluator().evaluate(
        task="Implement feature",
        output={"result": "done"},
        execution_status="failed",
    )
    assert result.status == "failed"


def test_missing_output_fails_evaluation():
    result = TaskEvaluator().evaluate(
        task="Implement feature",
        output=None,
    )
    assert result.status == "failed"


def test_success_without_validation_needs_review():
    result = TaskEvaluator().evaluate(
        task="Implement feature",
        output={"result": "completed"},
        evidence=["Implementation output returned"],
    )
    assert result.status == "needs_review"


def test_agent_self_reported_validation_needs_review():
    result = TaskEvaluator().evaluate(
        task="Implement feature",
        output={
            "result": "completed",
            "verified": True,
        },
        evidence=["Test suite passed"],
        action="implementation",
    )
    assert result.status == "needs_review"


def test_runtime_test_evidence_passes_implementation():
    result = TaskEvaluator().evaluate(
        task="Implement feature",
        output={"result": "completed", "verified": True},
        evidence=[{
            "source": "arani_tool_runtime",
            "tool": "run_pytest",
            "status": "success",
            "result": "PYTEST STATUS: PASSED\nExit code: 0",
        }],
        action="implementation",
    )
    assert result.status == "passed"


def test_document_creation_requires_write_and_readback_evidence():
    write_only = TaskEvaluator().evaluate(
        task="Create a Word document",
        output={"status": "completed"},
        evidence=[{
            "source": "arani_tool_runtime",
            "tool": "create_docx_document",
            "status": "success",
            "result": "created",
        }],
        action="write",
    )
    complete_round_trip = TaskEvaluator().evaluate(
        task="Create a Word document",
        output={"status": "completed"},
        evidence=[
            {
                "source": "arani_tool_runtime",
                "tool": "create_docx_document",
                "status": "success",
                "result": "created",
            },
            {
                "source": "arani_tool_runtime",
                "tool": "extract_docx_text",
                "status": "success",
                "result": "requested document content",
            },
        ],
        action="write",
    )

    assert write_only.status == "needs_review"
    assert complete_round_trip.status == "passed"


def test_failed_agent_output_fails():
    result = TaskEvaluator().evaluate(
        task="Implement feature",
        output={"status": "failed", "error": "Implementation error"},
    )
    assert result.status == "failed"


def test_evaluation_score_is_bounded():
    result = TaskEvaluator().evaluate(
        task="Test task",
        output={"verified": True},
        evidence=["Test evidence"],
    )
    assert 0 <= result.score <= 100


def test_evaluation_result_is_serializable():
    result = TaskEvaluator().evaluate(
        task="Test task",
        output={"verified": True},
        evidence=[{
            "source": "arani_tool_runtime",
            "tool": "run_pytest",
            "status": "success",
            "result": "PYTEST STATUS: PASSED\nExit code: 0",
        }],
        action="test",
    )
    report = result.to_dict()

    assert report["status"] == "passed"
    assert "checks" in report
    assert "reasons" in report
    assert "evidence" in report

