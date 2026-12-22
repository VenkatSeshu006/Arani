"""Arani test execution agent."""

from typing import Any

from agents.base_agent import BaseAgent


class TestAgent(BaseAgent):
    """Runs explicitly requested tests through Arani's bounded pytest tool."""

    ALLOWED_TOOLS = {
        "list_files", "read_file", "discover_tests", "plan_tests",
        "analyze_test_results", "check_python_syntax", "run_pytest", "run_node_check",
        "run_tool_pipeline", "run_arani_pytest",
    }

    def __init__(self, agent_factory=None):
        super().__init__(
            name="TestAgent",
            description="Discovers and executes project tests with Arani's bounded pytest runner.",
            capabilities=["testing"],
        )
        self.agent_factory = agent_factory

    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        if self.agent_factory is None:
            from core.agent import AraniAgent

            runner = AraniAgent(allowed_tools=self.ALLOWED_TOOLS)
        else:
            runner = self.agent_factory()

        result = runner.run(task, context=context)
        test_runs = [
            item for item in getattr(runner, "last_tool_results", [])
            if item.get("tool") in {"run_pytest", "run_arani_pytest"}
        ]
        latest_test = test_runs[-1] if test_runs else None
        pytest_output = str(latest_test.get("result", "")) if latest_test else ""
        from tools.test_runner import pytest_passed
        passed = bool(
            getattr(runner, "last_task_status", None) == "completed"
            and latest_test
            and latest_test.get("status") == "success"
            and pytest_passed(pytest_output, require_exit=True)
        )
        failed = bool(
            latest_test
            and (latest_test.get("status") != "success"
                 or "PYTEST STATUS: FAILED" in pytest_output
                 or "PYTEST STATUS: TIMEOUT" in pytest_output
                 or "TEST RUN BLOCKED" in pytest_output)
        )

        return {
            "agent": self.name,
            "task": task,
            "status": "completed" if passed else "failed" if failed else "needs_review",
            "verified": passed,
            "result": result,
            "test_evidence": pytest_output or None,
            "tool_evidence": self.collect_tool_evidence(runner),
            "context": context or {},
        }
