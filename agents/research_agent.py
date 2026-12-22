"""Arani Research Agent."""

from typing import Any
from agents.base_agent import BaseAgent


class ResearchAgent(BaseAgent):
    """Agent responsible for research and information gathering."""

    ALLOWED_TOOLS = {
        "list_files", "read_file", "analyze_codebase", "search_codebase", "project_health_snapshot", "inspect_file",
        "inspect_url_safety", "web_search", "fetch_webpage",
        "extract_web_content", "research_topic", "render_webpage",
        "research_topic_ai", "crm_upsert_contact", "crm_create_or_move_deal", "admin_track", "prospect_build_pack",
    }

    def __init__(self, agent_factory=None):
        super().__init__(
            name="ResearchAgent",
            description="Researches topics, gathers evidence, and synthesizes information.",
            capabilities=["research", "web_search", "information_gathering"],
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
