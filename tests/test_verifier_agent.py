from agents.verifier_agent import VerifierAgent


def test_verifier_does_not_trust_agent_self_reported_validation():
    result = VerifierAgent().run(
        task="Implement feature",
        context={
            "output": {"result": "completed", "verified": True},
            "evidence": ["Validation passed"],
        },
    )
    assert result["status"] == "needs_review"
    assert result["verification"]["checks"]["explicit_validation"] is False


def test_verifier_marks_unvalidated_output_for_review():
    result = VerifierAgent().run(
        task="Implement feature",
        context={"output": {"result": "completed"}},
    )
    assert result["status"] == "needs_review"


def test_verifier_fails_explicit_failure():
    result = VerifierAgent().run(
        task="Implement feature",
        context={"output": {"status": "failed", "error": "Build failed"}},
    )
    assert result["status"] == "failed"


def test_verifier_fails_missing_output():
    result = VerifierAgent().run(
        task="Implement feature",
        context={},
    )
    assert result["status"] == "failed"


def test_verifier_returns_structured_report():
    result = VerifierAgent().run(
        task="Implement feature",
        context={
            "output": {"result": "completed"},
            "evidence": ["Output received"],
        },
    )
    assert result["agent"] == "VerifierAgent"
    assert "verification" in result
    assert "checks" in result["verification"]
    assert "reasons" in result["verification"]
    assert "evidence" in result["verification"]


def test_verifier_uses_latest_execution_result_from_shared_context():
    result = VerifierAgent().run(
        task="Verify the test run",
        context={
            "action": "test",
            "execution_results": [{
                "status": "completed",
                "output": {
                    "agent": "TestAgent",
                    "status": "completed",
                    "verified": True,
                    "tool_evidence": [{
                        "source": "arani_tool_runtime",
                        "tool": "run_pytest",
                        "status": "success",
                        "result": "PYTEST STATUS: PASSED\nExit code: 0",
                    }],
                },
                "error": None,
            }],
        },
    )

    assert result["status"] == "passed"
    assert result["verification"]["checks"]["explicit_validation"] is True
