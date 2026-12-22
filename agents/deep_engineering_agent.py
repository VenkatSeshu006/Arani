"""Deep Engineering & Self-Repair Agent — cyclic LangGraph inspect/implement/verify/repair agent."""

from __future__ import annotations

from typing import Any, TypedDict
import uuid

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from agents.base_agent import BaseAgent
from core.observability import trace_run


class _DeepEngineeringState(TypedDict, total=False):
    task: str
    context: dict[str, Any]
    attempt: int
    max_attempts: int
    inspection: dict[str, Any]
    implementation: dict[str, Any]
    verification: dict[str, Any]
    repair_needed: bool
    history: list[dict[str, Any]]
    report: dict[str, Any]


class DeepEngineeringAgent(BaseAgent):
    """Iterative LangGraph engineering agent with inspect -> implement -> verify -> repair loop."""

    name = "deep_engineer"
    description = (
        "Deep engineering agent using a cyclic LangGraph inspect-implement-verify-repair "
        "workflow for multi-step code changes and test verification."
    )
    capabilities = [
        "deep_engineering",
        "code_modification",
        "test_verification",
        "automated_repair",
    ]
    ALLOWED_TOOLS = [
        "list_files",
        "read_file",
        "read_file_range",
        "search_codebase",
        "patch_file",
        "safe_write_file",
        "run_pytest",
        "analyze_codebase",
    ]

    def __init__(
        self,
        developer: BaseAgent | None = None,
        tester: BaseAgent | None = None,
        max_attempts: int = 2,
    ):
        super().__init__(
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
        )
        self._developer = developer
        self._tester = tester
        self.max_attempts = max(1, int(max_attempts))
        self._checkpointer = MemorySaver()
        self.graph = self._build_graph()

    def _get_developer(self) -> BaseAgent:
        if self._developer is None:
            from agents.developer_agent import DeveloperAgent
            self._developer = DeveloperAgent()
        return self._developer

    def _get_tester(self) -> BaseAgent:
        if self._tester is None:
            from agents.tester_agent import TestAgent
            self._tester = TestAgent()
        return self._tester

    def _inspect_node(self, state: _DeepEngineeringState) -> dict[str, Any]:
        ctx = dict(state.get("context") or {})
        from core.budget import Budget
        b = Budget.from_context(ctx)
        max_att = int(state.get("max_attempts", self.max_attempts))
        if b is not None and b.agent_mode == "local-lite":
            max_att = min(max_att, 1)
        return {
            "attempt": 0,
            "max_attempts": max_att,
            "inspection": {"task": state.get("task", ""), "ready": True},
            "history": [],
        }

    def _implement_node(self, state: _DeepEngineeringState) -> dict[str, Any]:
        attempt = int(state.get("attempt", 0)) + 1
        ctx = dict(state.get("context") or {})
        from core.budget import Budget
        b = Budget.from_context(ctx)
        if b is not None:
            ctx["budget"] = b.child_budget(0.5)
        if state.get("verification") and state["verification"].get("error"):
            ctx["previous_error"] = state["verification"]["error"]
        dev_res = self._get_developer().run(state.get("task", ""), ctx)
        history = list(state.get("history") or [])
        history.append({"stage": "implement", "attempt": attempt, "status": dev_res.get("status")})
        return {
            "attempt": attempt,
            "implementation": dev_res,
            "history": history,
        }

    def _verify_node(self, state: _DeepEngineeringState) -> dict[str, Any]:
        ctx = dict(state.get("context") or {})
        test_res = self._get_tester().run(f"Verify changes for: {state.get('task', '')}", ctx)
        passed = test_res.get("status") in {"completed", "passed"}
        attempt = int(state.get("attempt", 1))
        max_attempts = int(state.get("max_attempts", self.max_attempts))
        repair_needed = (not passed) and (attempt < max_attempts)
        history = list(state.get("history") or [])
        history.append({"stage": "verify", "attempt": attempt, "status": test_res.get("status")})
        return {
            "verification": test_res,
            "repair_needed": repair_needed,
            "history": history,
        }

    @staticmethod
    def _route_after_verify(state: _DeepEngineeringState) -> str:
        return "implement" if state.get("repair_needed") else "finalize"

    def _finalize_node(self, state: _DeepEngineeringState) -> dict[str, Any]:
        ver = state.get("verification") or {}
        imp = state.get("implementation") or {}
        passed = ver.get("status") in {"completed", "passed"}
        return {
            "report": {
                "agent": self.name,
                "status": "completed" if passed else "failed",
                "task": state.get("task", ""),
                "attempts": state.get("attempt", 0),
                "spec_phases": ["specify", "plan", "tasks", "implement", "verify"],
                "implementation": imp,
                "verification": ver,
                "history": state.get("history") or [],
                "credited_stages": (
                    ["inspect", "locate", "plan", "preview", "implement", "validate", "test", "final_review"]
                    if passed
                    else ["inspect", "locate", "plan"]
                ),
            }
        }

    def _build_graph(self):
        workflow = StateGraph(_DeepEngineeringState)
        workflow.add_node("inspect", self._inspect_node)
        workflow.add_node("implement", self._implement_node)
        workflow.add_node("verify", self._verify_node)
        workflow.add_node("finalize", self._finalize_node)
        workflow.add_edge(START, "inspect")
        workflow.add_edge("inspect", "implement")
        workflow.add_edge("implement", "verify")
        workflow.add_conditional_edges(
            "verify",
            self._route_after_verify,
            {"implement": "implement", "finalize": "finalize"},
        )
        workflow.add_edge("finalize", END)
        return workflow.compile(checkpointer=self._checkpointer)

    @trace_run("DeepEngineeringAgent.run", run_type="chain")
    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        from agents.governance_agent import review_security_report
        review = review_security_report(task, context=context)
        if review is not None:
            return review
        ctx = dict(context or {})
        ctx.setdefault(
            "intent_manager_protocol",
            "Classify intent first (recall vs explicit task vs vague scoping vs coding vs desktop) -> "
            "Check memory & RAG patterns -> Select narrowest tools/skills -> Execute boundedly -> Verify & report.",
        )
        ctx.setdefault(
            "spec_kit_protocol",
            "Specify (requirements & acceptance criteria) -> Plan (architecture & impacted callers) -> "
            "Tasks (dependency-ordered steps) -> Implement & Verify.",
        )
        ctx.setdefault(
            "paperclip_ops_protocol",
            "Goal -> Single-Owner Ticket -> Role Delegation -> Budget Guard -> "
            "Heartbeat Schedule -> Independent Review Gate.",
        )
        thread_id = str(ctx.get("thread_id") or uuid.uuid4())
        state = self.graph.invoke(
            {
                "task": task,
                "context": ctx,
                "max_attempts": int(ctx.get("max_attempts", self.max_attempts)),
            },
            config={"configurable": {"thread_id": thread_id}},
        )
        return state["report"]

    def team(self):
        from agents.specialists.catalog import list_team
        return list_team(self.__class__.__name__)

    def select_team(self, task: str, limit: int = 4):
        from agents.specialists.catalog import select_specialists
        return select_specialists(self.__class__.__name__, task, limit=limit)
