"""Arani Developer Agent."""

from typing import Any
from agents.base_agent import BaseAgent


class DeveloperAgent(BaseAgent):
    """Agent responsible for software development tasks."""

    ALLOWED_TOOLS = {
        "list_files", "read_file", "read_file_range", "analyze_codebase", "search_codebase", "project_health_snapshot",
        "git_status", "git_diff", "inspect_file",
        "preview_file_change", "safe_write_file", "patch_file", "create_directory",
        "create_chart_svg", "create_html_report", "create_docx_document",
        "create_pptx_presentation", "create_xlsx_workbook",
        "document_create_presentation", "document_add_title_slide", "document_add_text_slide",
        "document_add_chart_slide", "document_save_presentation",
        "document_create_workbook", "document_add_sheet", "document_add_data",
        "document_add_formula", "document_format_cells", "document_save_workbook",
        "preview_structured_document_edit", "safe_write_structured_document_edit",
        "verify_structured_document_edit", "analyze_xlsx", "extract_docx_text",
        "extract_pptx_text",
        "create_development_plan", "analyze_error", "discover_tests",
        "plan_tests", "analyze_test_results", "create_developer_workflow",
        "check_python_syntax", "run_pytest", "run_node_check",
        "execute_workspace_python", "run_tool_pipeline",
        "preview_arani_source_change", "validate_arani_source_candidate",
        "safe_write_arani_source", "run_arani_pytest",
    }

    def __init__(self, agent_factory=None):
        super().__init__(
            name="DeveloperAgent",
            description="Implements code changes, develops features, and fixes software defects.",
            capabilities=["development", "coding", "implementation", "debugging"],
        )
        self.agent_factory = agent_factory

    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.agent_factory is None:
            from core.agent import AraniAgent

            runner = AraniAgent(allowed_tools=self.ALLOWED_TOOLS)
        else:
            runner = self.agent_factory()

        result = runner.run(task, context=context)
        verified = getattr(runner, "last_task_status", None) == "completed"
        return {
            "agent": self.name,
            "task": task,
            "status": getattr(runner, "last_task_status", None) or "needs_review",
            "verified": verified,
            "result": result,
            "tool_evidence": self.collect_tool_evidence(runner),
            "context": context or {},
        }
