"""Arani deterministic task-output evaluation engine."""

from typing import Any


class EvaluationResult:
    """Structured result of evaluating an agent execution."""

    def __init__(
        self,
        status: str,
        score: int,
        checks: dict[str, bool],
        reasons: list[str],
        evidence: list[str],
    ):
        self.status = status
        self.score = max(0, min(100, score))
        self.checks = checks
        self.reasons = reasons
        self.evidence = evidence

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "score": self.score,
            "checks": self.checks,
            "reasons": self.reasons,
            "evidence": self.evidence,
        }


class TaskEvaluator:
    """Evaluate execution outcomes using deterministic evidence."""

    PLACEHOLDER_STATUSES = {
        "not_implemented",
        "not implemented",
        "placeholder",
    }

    SUCCESS_STATUSES = {"completed", "success", "passed"}
    FAILURE_STATUSES = {"failed", "failure", "error"}

    def evaluate(
        self,
        task: str,
        output: Any,
        execution_status: str = "completed",
        evidence: list[Any] | None = None,
        action: str | None = None,
    ) -> EvaluationResult:
        evidence = list(evidence or [])
        reasons: list[str] = []

        normalized_execution = str(execution_status).lower().strip()

        execution_success = normalized_execution in self.SUCCESS_STATUSES
        output_present = output is not None and output != "" and output != {}
        implementation_available = True
        explicit_validation = False
        explicit_agent_failure = False
        runtime_evidence = [
            item for item in evidence
            if isinstance(item, dict)
            and item.get("source") in {"arani_tool_runtime", "vision_agent_runtime"}
            and (item.get("status") == "success" or item.get("tool") in {"run_pytest", "run_arani_pytest"})
            and isinstance(item.get("tool"), str)
        ]

        if isinstance(output, dict):
            agent_status = str(output.get("status", "")).lower().strip()

            if agent_status in self.PLACEHOLDER_STATUSES:
                implementation_available = False
                reasons.append("Agent output indicates functionality is not implemented.")

            if agent_status in self.FAILURE_STATUSES:
                explicit_agent_failure = True
                reasons.append("Agent output reports failure.")

            explicit_validation = self._has_independent_validation(
                action,
                output,
                runtime_evidence,
            )

        checks = {
            "execution_success": execution_success,
            "output_present": output_present,
            "implementation_available": implementation_available,
            "explicit_validation": explicit_validation,
            "evidence_present": bool(runtime_evidence),
            "task_present": bool(task.strip()),
        }

        if not execution_success:
            reasons.append(f"Execution status is '{execution_status}'.")
        if not output_present:
            reasons.append("No usable output was returned.")
        if not task.strip():
            reasons.append("Task description is missing.")

        score = sum(checks.values()) * 100 // len(checks)

        if not execution_success or not output_present or not task.strip() or explicit_agent_failure:
            status = "failed"
        elif not implementation_available:
            status = "needs_review"
        elif explicit_validation:
            status = "passed"
        else:
            status = "needs_review"
            reasons.append("Output lacks explicit validation evidence.")

        if status == "passed":
            reasons.append("Explicit validation evidence was detected.")

        return EvaluationResult(
            status=status,
            score=score,
            checks=checks,
            reasons=reasons,
            evidence=evidence,
        )

    @staticmethod
    def _has_independent_validation(
        action: str | None,
        output: dict[str, Any],
        evidence: list[dict[str, Any]],
    ) -> bool:
        """Require observable tool evidence rather than agent-supplied success flags."""
        tools = {item["tool"] for item in evidence if item.get("status") == "success"}
        normalized_action = str(action or "").strip().lower()

        if normalized_action in {"test", "implementation"}:
            from tools.test_runner import pytest_passed
            for item in reversed(evidence):
                if item["tool"] in {"run_pytest", "run_arani_pytest"}:
                    return item.get("status") == "success" and pytest_passed(item.get("result"), require_exit=True)
                if item["tool"] in {"safe_write_file", "patch_file", "write_file"}:
                    return False
            return False

        if normalized_action in {"write", "writer"}:
            write_tools = {
                "create_docx_document", "create_pptx_presentation",
                "create_xlsx_workbook", "document_save_presentation",
                "document_save_workbook", "create_html_report",
            }
            readback_tools = {
                "extract_docx_text", "extract_pptx_text", "analyze_xlsx",
                "read_file", "inspect_file",
            }
            return bool(tools & write_tools) and bool(tools & readback_tools)

        if normalized_action == "verify":
            verification = output.get("verification")
            return (
                output.get("agent") == "VerifierAgent"
                and output.get("status") == "passed"
                and isinstance(verification, dict)
                and verification.get("status") == "passed"
            )

        if normalized_action in {"desktop", "vision"}:
            return (
                output.get("success") is True
                and bool(str(output.get("result", "")).strip())
            )

        tool_groups = {
            "research": {
                "research_topic", "research_topic_ai", "web_search",
                "fetch_webpage", "extract_web_content",
            },
            "inspect": {
                "read_file", "read_file_range", "inspect_file", "list_files",
                "search_codebase", "analyze_codebase", "project_health_snapshot",
            },
            "analyze_data": {
                "calculate", "analyze_csv", "analyze_json", "analyze_xlsx",
                "extract_docx_text", "extract_pdf_text", "extract_pptx_text",
                "extract_image_text", "transcribe_wav", "synthesize_speech",
                "capture_microphone_speech",
            },
        }
        expected_tools = tool_groups.get(normalized_action)
        return bool(expected_tools and tools & expected_tools)

