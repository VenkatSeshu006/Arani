"""Arani Planner Agent."""

from typing import Any
from agents.base_agent import BaseAgent
from core.planner import AraniPlanner


class PlannerAgent(BaseAgent):
    """Agent responsible for planning and task decomposition."""

    def __init__(self, planner: AraniPlanner | None = None):
        super().__init__(
            name="PlannerAgent",
            description="Breaks user requests into structured plans across Arani's available capabilities.",
            capabilities=["planning", "task_decomposition", "workflow_design"],
        )
        self.planner = planner or AraniPlanner()

    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        plan = self.planner.create_plan(task)

        return {
            "agent": self.name,
            "task": task,
            "status": "completed",
            "plan": plan.model_dump(),
            "context": context or {},
        }
