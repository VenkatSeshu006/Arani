"""
Arani Completion Verification Engine
Reliability Engine v0.5

Supports execution evidence and optional workflow-stage evidence.
"""

import json
from typing import Any


class VerificationResult:
    def __init__(
        self,
        passed: bool,
        reasons: list[str],
        successful_actions: int,
        failed_actions: int,
        missing_stages: list[str] | None = None,
        warnings: list[str] | None = None,
    ):
        self.passed = passed
        self.reasons = reasons
        self.successful_actions = successful_actions
        self.failed_actions = failed_actions
        self.missing_stages = missing_stages or []
        self.warnings = warnings or []

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reasons": self.reasons,
            "successful_actions": self.successful_actions,
            "failed_actions": self.failed_actions,
            "missing_stages": self.missing_stages,
            "warnings": self.warnings,
        }

    def __str__(self) -> str:
        status = "PASSED" if self.passed else "FAILED"
        base = (
            f"Verification {status} | "
            f"Successful actions: {self.successful_actions} | "
            f"Failed actions: {self.failed_actions} | "
            f"Missing stages: {self.missing_stages} | "
            f"Reasons: {'; '.join(self.reasons)}"
        )
        if self.warnings:
            return f"{base} | Warnings: {'; '.join(self.warnings)}"
        return base


class CompletionVerifier:
    """Verify execution evidence and optional workflow-stage evidence."""

    def __init__(
        self,
        minimum_successful_actions: int = 1,
        block_on_unresolved_failures: bool = True,
        required_stages: list[str] | None = None,
    ):
        self.minimum_successful_actions = max(
            0, minimum_successful_actions
        )
        self.block_on_unresolved_failures = (
            block_on_unresolved_failures
        )
        self.required_stages = list(required_stages or [])

    @staticmethod
    def _signature(entry: dict) -> str:
        return entry.get("signature", "")

    def verify(
        self,
        history: list[dict],
        stage_evidence: list[str] | None = None,
    ) -> VerificationResult:
        successful = [
            entry for entry in history
            if entry.get("status") == "success"
        ]

        failed = [
            entry for entry in history
            if entry.get("status") == "failed"
        ]

        reasons = []

        if len(successful) < self.minimum_successful_actions:
            reasons.append(
                "Insufficient successful tool execution evidence."
            )

        successful_signatures = {
            self._signature(entry) for entry in successful
        }
        # Recover discovery failures only when a successful equivalent action
        # later provides usable discovery evidence.
        recovery_map = {
            "inspect_file": {"inspect_file", "read_file", "read_file_range", "extract_pptx_text", "extract_docx_text", "analyze_xlsx", "list_files"},
            "read_file": {"inspect_file", "read_file", "read_file_range", "extract_pptx_text", "extract_docx_text", "analyze_xlsx"},
            "read_file_range": {"inspect_file", "read_file", "read_file_range", "extract_pptx_text", "extract_docx_text", "analyze_xlsx"},
            "list_files": {"list_files", "inspect_file", "read_file", "read_file_range", "discover_tests"},
            "analyze_codebase": {"analyze_codebase", "list_files", "read_file", "read_file_range", "project_health_snapshot"},
            "discover_tests": {"discover_tests", "list_files", "inspect_file", "read_file"},
            "safe_write_file": {"safe_write_file", "patch_file"},
            "patch_file": {"safe_write_file", "patch_file"},
            "run_pytest": {"run_pytest"},
            "document_create_presentation": {"document_create_presentation", "create_pptx_presentation"},
            "create_pptx_presentation": {"create_pptx_presentation", "document_create_presentation", "document_save_presentation"},
            "document_add_title_slide": {"document_add_title_slide", "create_pptx_presentation"},
            "document_add_text_slide": {"document_add_text_slide", "create_pptx_presentation"},
            "document_add_chart_slide": {"document_add_chart_slide", "create_pptx_presentation"},
            "document_save_presentation": {"document_save_presentation", "create_pptx_presentation"},
            "document_create_workbook": {"document_create_workbook", "create_xlsx_workbook"},
            "create_xlsx_workbook": {"create_xlsx_workbook", "document_create_workbook", "document_save_workbook"},
            "document_save_workbook": {"document_save_workbook", "create_xlsx_workbook"},
            "create_docx_document": {"create_docx_document"},
            "web_search": {"web_search", "research_topic", "research_topic_ai", "fetch_webpage"},
            "fetch_webpage": {"fetch_webpage", "web_search", "research_topic", "research_topic_ai"},
            "research_topic": {"research_topic", "research_topic_ai", "web_search"},
            "research_topic_ai": {"research_topic_ai", "research_topic", "web_search"},
        }
        # Resolve failures only when later successful evidence demonstrates recovery.
        # Equivalent recovery is intentionally narrow and action-specific.
        unresolved_failures = []
        for failed_index, failed_entry in enumerate(history):
            if failed_entry.get("status") != "failed":
                continue
            failed_signature = self._signature(failed_entry)
            if failed_signature in successful_signatures:
                continue

            failed_action = failed_entry.get("action")
            later_successes = [
                entry for entry in history[failed_index + 1:]
                if entry.get("status") == "success"
            ]
            recoverable_actions = recovery_map.get(failed_action, set())
            recovered = any(
                entry.get("action") in recoverable_actions
                for entry in later_successes
            )
            # If the failure was an invalid/hallucinated tool name (not in recovery_map)
            # and the agent recovered by executing real registered tools afterward, allow completion.
            err_text = str(failed_entry.get("result") or failed_entry.get("summary") or "").lower()
            if (
                not recovered
                and failed_action not in recovery_map
                and (
                    "does not exist" in err_text
                    or "is not allowed" in err_text
                    or "not available" in err_text
                    or "invalid tool" in err_text
                    or "invalid arguments for tool" in err_text
                    or "unexpected keyword argument" in err_text
                    or "missing a required argument" in err_text
                )
                and later_successes
            ):
                recovered = True

            if not recovered:
                unresolved_failures.append(failed_entry)
        if self.block_on_unresolved_failures and unresolved_failures:
            reasons.append(
                f"{len(unresolved_failures)} unresolved tool failure(s) remain."
            )

        supplied_stages = set(stage_evidence or [])
        missing_stages = [
            stage for stage in self.required_stages
            if stage not in supplied_stages
        ]

        if missing_stages:
            reasons.append(
                "Missing required workflow stages: "
                + ", ".join(missing_stages)
            )

        warnings: list[str] = []
        for entry in successful:
            if entry.get("action") in {"research_topic", "research_topic_ai"}:
                res = entry.get("result") if entry.get("result") is not None else entry.get("summary")
                if isinstance(res, str):
                    try:
                        res = json.loads(res)
                    except ValueError:
                        res = None
                if isinstance(res, dict) and res.get("report_quality") == "needs_review":
                    warnings.extend(res.get("quality_warnings", []))

        return VerificationResult(
            passed=not reasons,
            reasons=reasons or ["Execution evidence is sufficient."],
            successful_actions=len(successful),
            failed_actions=len(failed),
            missing_stages=missing_stages,
            warnings=warnings,
        )

