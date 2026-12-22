"""Arani Writer Agent."""

from typing import Any
from agents.base_agent import BaseAgent


class WriterAgent(BaseAgent):
    """Agent responsible for writing, documentation, and drafting deliverables."""

    ALLOWED_TOOLS = {
        "list_files", "read_file", "read_file_range", "inspect_file",
        "preview_file_change", "safe_write_file", "patch_file", "create_directory",
        "create_html_report", "create_docx_document", "create_pptx_presentation",
        "document_create_presentation", "document_add_title_slide",
        "document_add_text_slide", "document_save_presentation",
        "extract_docx_text", "extract_pptx_text", "create_xlsx_workbook", "analyze_xlsx",
    }

    def __init__(self, agent_factory=None):
        super().__init__(
            name="WriterAgent",
            description="Drafts documents, reports, presentations, and documentation.",
            capabilities=["writing", "documentation", "drafting"],
        )
        self.agent_factory = agent_factory

    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.agent_factory is None:
            from core.agent import AraniAgent

            runner = AraniAgent(allowed_tools=self.ALLOWED_TOOLS, role="research")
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
