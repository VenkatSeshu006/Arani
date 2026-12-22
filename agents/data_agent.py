"""Read-only agent for structured workspace data."""

from typing import Any

from agents.base_agent import BaseAgent


class DataAgent(BaseAgent):
    ALLOWED_TOOLS = {
        "list_files", "calculate", "analyze_csv", "analyze_json", "analyze_xlsx",
        "extract_docx_text", "extract_pdf_text", "extract_pptx_text",
        "extract_image_text",
        "transcribe_wav",
        "synthesize_speech",
        "capture_microphone_speech",
    }

    def __init__(self, agent_factory=None):
        super().__init__(
            name="DataAgent",
            description="Performs safe arithmetic, bounded workspace data analysis and extraction, and explicitly requested local speech input/output.",
            capabilities=["data_analysis", "arithmetic", "csv_analysis", "json_analysis", "spreadsheet_analysis", "document_extraction", "presentation_extraction", "image_ocr", "speech_transcription", "speech_synthesis", "microphone_capture"],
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
