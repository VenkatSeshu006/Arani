"""Arani Orchestrator Agent — plans, delegates, executes, and reports."""

import atexit
from pathlib import Path
import threading
from typing import Any, TypedDict
import uuid

from agents.base_agent import BaseAgent
from core.agent_registry import AgentRegistry
from core.agent_dispatcher import AgentDispatcher
from core.task_delegator import DelegationResult, TaskAssignment, TaskDelegator
from core.planner import AraniPlanner, TaskPlan
from core.evaluation import TaskEvaluator
from core.task_critic import TaskCritic
from core.supervisor_policy import classify_plan_risks

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class _SupervisorState(TypedDict, total=False):
    task: str
    planning_request: str
    context: dict[str, Any]
    plan: dict[str, Any]
    report: dict[str, Any]
    repair_plan: dict[str, Any]
    assignments: list[dict[str, Any]]
    unassigned: list[dict[str, Any]]
    status: str
    error: str
    thread_id: str
    approval_items: list[dict[str, Any]]
    approval_granted: bool
    review_cycles: int
    max_review_cycles: int
    repair_targets: list[int]
    decisions: list[dict[str, Any]]
    next_action: str
    interrupted: bool


_checkpointer_lock = threading.Lock()
_checkpointer_contexts: dict[str, Any] = {}
_checkpointers: dict[str, Any] = {}


def _close_checkpointers() -> None:
    for manager in list(_checkpointer_contexts.values()):
        manager.__exit__(None, None, None)


atexit.register(_close_checkpointers)


def _get_sqlite_checkpointer(path: str | Path):
    path = Path(path).resolve()
    key = str(path)
    with _checkpointer_lock:
        if key not in _checkpointers:
            path.parent.mkdir(parents=True, exist_ok=True)
            manager = SqliteSaver.from_conn_string(key)
            checkpointer = manager.__enter__()
            checkpointer.setup()
            _checkpointer_contexts[key] = manager
            _checkpointers[key] = checkpointer
        return _checkpointers[key]


class OrchestratorAgent(BaseAgent):
    """Coordinates planning, delegation, specialist execution, and reporting."""

    def __init__(
        self,
        planner: AraniPlanner | None = None,
        registry: AgentRegistry | None = None,
        delegator: TaskDelegator | None = None,
        dispatcher: AgentDispatcher | None = None,
        arani_agent_options: dict[str, Any] | None = None,
        progress_callback=None,
        risk_approval_callback=None,
        max_review_cycles: int = 3,
        checkpoint_path: str | Path | None = None,
        checkpointer=None,
    ):
        super().__init__(
            name="OrchestratorAgent",
            description="Coordinates planning, delegation, specialist execution, recovery, and verification.",
            capabilities=[
                "orchestration",
                "coordination",
                "task_delegation",
                "workflow_management",
            ],
        )

        self.planner = planner or AraniPlanner()
        self.arani_agent_options = dict(arani_agent_options or {})
        self._source_change_approval_is_enforced = (
            registry is None
            and callable(self.arani_agent_options.get("arani_upgrade_approval_callback"))
        )

        # Default standalone registry excludes the Orchestrator and Planner
        # to avoid circular execution and redundant planning.
        if registry is None:
            registry = self._create_execution_registry(self.arani_agent_options)

        self.registry = registry
        self.delegator = delegator or TaskDelegator(registry)
        self.dispatcher = dispatcher or AgentDispatcher(registry)
        self.evaluator = TaskEvaluator()
        self.critic = TaskCritic()
        self.progress_callback = progress_callback
        if not isinstance(max_review_cycles, int) or not 0 <= max_review_cycles <= 3:
            raise ValueError("max_review_cycles must be an integer between 0 and 3.")
        self.max_review_cycles = max_review_cycles
        self.risk_approval_callback = risk_approval_callback
        self.thread_checkpointer = checkpointer or _get_sqlite_checkpointer(
            checkpoint_path
            or Path(__file__).resolve().parents[1] / "data" / "arani_supervisor.sqlite3"
        )
        self.graph = self._build_graph()

    def _emit_progress(self, event):
        if self.progress_callback:
            try:
                self.progress_callback(event)
            except Exception:
                pass

    @staticmethod
    def _create_execution_registry(arani_agent_options=None) -> AgentRegistry:
        """Build a standalone registry of execution-capable agents."""
        from agents.bootstrap import create_execution_registry

        return create_execution_registry(
            arani_agent_options=arani_agent_options,
            scoped_agent_factory=_scoped_arani_agent,
        )
    def _plan_node(self, state: _SupervisorState) -> dict[str, Any]:
        self._emit_progress({
            "type": "planning_started",
            "task": state["task"],
            "thread_id": state["thread_id"],
        })
        try:
            plan = self.planner.create_plan(state.get("planning_request", state["task"]))
        except Exception as exc:
            return {
                "status": "planning_failed",
                "error": f"{type(exc).__name__}: {exc}",
                "plan": None,
            }

        plan_data = plan.model_dump()
        self._emit_progress({
            "type": "plan_ready",
            "plan": plan_data,
            "thread_id": state["thread_id"],
        })
        return {"plan": plan_data, "status": "planned"}

    def _risk_gate_node(self, state: _SupervisorState) -> dict[str, Any]:
        plan = state.get("plan")
        if not isinstance(plan, dict):
            return {"status": "planning_failed", "approval_granted": False}

        approval_items = classify_plan_risks(state["task"], plan)
        if self._source_change_approval_is_enforced:
            approval_items = [
                item for item in approval_items
                if item["category"] != "arani_self_modification"
            ]
        if not approval_items:
            return {"approval_items": [], "approval_granted": True}

        request = {
            "task": state["task"],
            "thread_id": state["thread_id"],
            "task_id": state.get("context", {}).get("task_id"),
            "items": approval_items,
        }
        self._emit_progress({
            "type": "supervisor_approval_requested",
            **request,
        })

        if self.risk_approval_callback is None:
            decision = interrupt({
                "kind": "supervisor_high_impact_action",
                **request,
            })
        else:
            decision = self.risk_approval_callback(
                "supervisor_high_impact_action",
                request,
            )

        approved = (
            decision is True
            or isinstance(decision, dict) and decision.get("approved") is True
        )
        self._emit_progress({
            "type": "supervisor_approval_resolved",
            "approved": approved,
            "thread_id": state["thread_id"],
            "task_id": request["task_id"],
        })
        return {
            "approval_items": approval_items,
            "approval_granted": approved,
            "status": "approved" if approved else "approval_denied",
        }

    def _delegate_node(self, state: _SupervisorState) -> dict[str, Any]:
        plan_data = state.get("plan")
        if not isinstance(plan_data, dict):
            return {"status": "planning_failed", "error": "No valid plan to delegate."}

        delegation = self.delegator.delegate(TaskPlan.model_validate(plan_data))
        assignments = [
            {
                "step_number": assignment.step_number,
                "description": assignment.description,
                "action": assignment.action,
                "agent_name": assignment.agent_name,
                "capability": assignment.capability,
                "depends_on": assignment.depends_on,
                "expected_outputs": assignment.expected_outputs,
                "acceptance_criteria": assignment.acceptance_criteria,
                "output_schema": assignment.output_schema,
            }
            for assignment in delegation.assignments
        ]
        self._emit_progress({
            "type": "delegation_ready",
            "assignments": [
                {**item, "status": "queued"} for item in assignments
            ],
            "unassigned": delegation.unassigned,
            "thread_id": state["thread_id"],
        })
        return {
            "assignments": assignments,
            "unassigned": delegation.unassigned,
        }

    def _execute_node(self, state: _SupervisorState) -> dict[str, Any]:
        is_repair = bool(state.get("repair_targets"))
        plan_data = state.get("repair_plan") if is_repair else state.get("plan")
        if not isinstance(plan_data, dict):
            return {"status": "planning_failed", "error": "No valid plan to execute."}
        plan = TaskPlan.model_validate(plan_data)
        if state.get("repair_targets"):
            delegation = self.delegator.delegate(plan)
        else:
            delegation = DelegationResult(
                assignments=[
                    TaskAssignment(
                        step_number=item["step_number"],
                        description=item["description"],
                        action=item["action"],
                        agent_name=item["agent_name"],
                        capability=item["capability"],
                        depends_on=list(item.get("depends_on") or []),
                        expected_outputs=list(item.get("expected_outputs") or []),
                        acceptance_criteria=list(item.get("acceptance_criteria") or []),
                        output_schema=item.get("output_schema"),
                    )
                    for item in state.get("assignments", [])
                ],
                unassigned=state.get("unassigned", []),
            )
        execution_context = dict(state.get("context") or {})
        execution_context["_supervisor_approved_risks"] = (
            [
                item["category"]
                for item in state.get("approval_items", [])
                if isinstance(item, dict) and isinstance(item.get("category"), str)
            ]
            if state.get("approval_granted")
            else []
        )
        report = self._run_plan(
            state["task"],
            context=execution_context,
            plan=plan,
            delegation=delegation,
        )
        if is_repair:
            report = self._merge_repair_report(state.get("report", {}), report)
        return {"report": report, "status": report["status"]}

    @staticmethod
    def _merge_repair_report(
        previous: dict[str, Any],
        repair: dict[str, Any],
    ) -> dict[str, Any]:
        """Merge a failed-step retry without rerunning or losing completed work."""
        report = dict(previous)
        report["execution"] = [*previous.get("execution", []), *repair.get("execution", [])]
        retried = {item["step_number"] for item in repair.get("execution", [])}
        verification_by_step = {
            item["step_number"]: item
            for item in previous.get("verification", {}).get("records", [])
            if item["step_number"] not in retried
        }
        verification_by_step.update({
            item["step_number"]: item
            for item in repair.get("verification", {}).get("records", [])
        })
        verification_records = list(verification_by_step.values())
        counts = {
            status: sum(item.get("status") == status for item in verification_records)
            for status in ("passed", "failed", "needs_review")
        }
        if verification_records and counts["passed"] == len(verification_records):
            verification_status = "passed"
        elif counts["failed"]:
            verification_status = "failed"
        else:
            verification_status = "needs_review"
        report["verification"] = {
            "status": verification_status,
            "summary": counts,
            "records": verification_records,
        }
        summary = dict(previous.get("summary", {}))
        summary["completed_steps"] = counts["passed"]
        summary["failed_steps"] = counts["failed"]
        report["summary"] = summary

        if (
            verification_status == "passed"
            and not report.get("unassigned")
            and counts["passed"] == summary.get("total_steps")
        ):
            report["status"] = "completed"
        elif counts["passed"]:
            report["status"] = "partial"
        elif verification_status == "failed":
            report["status"] = "failed"
        elif report.get("unassigned") and not report.get("assignments"):
            report["status"] = "unsupported"
        else:
            report["status"] = "needs_review"
        if isinstance(report.get("plan"), dict):
            plan = TaskPlan.model_validate(report["plan"])
            report["critic"] = TaskCritic().critique_execution(plan, report)
            if report["status"] == "completed" and not report["critic"]["passed"]:
                report["status"] = "needs_review"
        return report

    def _supervisor_node(self, state: _SupervisorState) -> dict[str, Any]:
        report = state.get("report") or {}
        failed_steps = {
            item.get("step_number")
            for item in report.get("verification", {}).get("records", [])
            if item.get("status") == "failed"
        }
        latest_execution = {}
        for item in report.get("execution", []):
            latest_execution[item.get("step_number")] = item
        failed_steps.update(
            step_number
            for step_number, item in latest_execution.items()
            if item.get("status") == "failed"
        )
        failed_steps.discard(None)
        if (
            failed_steps
            and state.get("review_cycles", 0) < self.max_review_cycles
        ):
            cycles = state.get("review_cycles", 0) + 1
            decision = {
                "cycle": cycles,
                "action": "repair_failed_steps",
                "step_numbers": sorted(failed_steps),
            }
            self._emit_progress({
                "type": "supervisor_repair_selected",
                **decision,
                "thread_id": state["thread_id"],
            })
            return {
                "review_cycles": cycles,
                "repair_targets": sorted(failed_steps),
                "decisions": [*state.get("decisions", []), decision],
                "next_action": "repair",
            }

        reason = "acceptance_verified"
        if failed_steps:
            reason = "repair_cycle_limit_reached"
        elif report.get("status") != "completed":
            reason = "no_safe_repair_with_independent_evidence"
        decision = {
            "cycle": state.get("review_cycles", 0),
            "action": "stop",
            "reason": reason,
        }
        return {
            "decisions": [*state.get("decisions", []), decision],
            "next_action": "finish",
        }

    def _repair_node(self, state: _SupervisorState) -> dict[str, Any]:
        plan_data = state.get("plan")
        if not isinstance(plan_data, dict):
            return {"next_action": "finish"}

        plan = TaskPlan.model_validate(plan_data)
        targets = set(state.get("repair_targets", []))
        latest_errors = {}
        for item in (state.get("report") or {}).get("execution", []):
            if item.get("step_number") in targets:
                latest_errors[item["step_number"]] = (
                    item.get("error")
                    or "The prior result did not pass verification."
                )
        repair_steps = [
            step.model_copy(update={
                "description": (
                    f"{step.description}\n\n"
                    f"Supervisor repair cycle {state.get('review_cycles', 0)}: "
                    f"address this prior failure: "
                    f"{str(latest_errors.get(step.step_number, ''))[:500]}"
                ),
                "depends_on": [],
            })
            for step in plan.steps
            if step.step_number in targets
        ]
        if not repair_steps:
            return {"next_action": "finish"}

        report = state.get("report") or {}
        shared_context = {
            **state.get("context", {}),
            "_authorization_request": state["task"],
            "supervisor_previous_attempts": [
                {
                    "step_number": item.get("step_number"),
                    "status": item.get("status"),
                    "error": item.get("error"),
                    "output": item.get("output"),
                }
                for item in report.get("execution", [])
            ],
        }
        self._emit_progress({
            "type": "supervisor_repair_started",
            "cycle": state.get("review_cycles", 0),
            "step_numbers": sorted(targets),
            "thread_id": state["thread_id"],
        })
        repair_plan = plan.model_copy(update={"steps": repair_steps})
        return {
            "repair_plan": repair_plan.model_dump(),
            "context": shared_context,
        }

    def _finalize_node(self, state: _SupervisorState) -> dict[str, Any]:
        report = dict(state.get("report") or {})
        status = state.get("status", report.get("status", "needs_review"))
        if status in {"planning_failed", "approval_denied"}:
            report = {
                "agent": self.name,
                "task": state["task"],
                "status": status,
                "error": state.get("error"),
                "plan": state.get("plan"),
                "assignments": [],
                "unassigned": [],
                "execution": [],
                "verification": {
                    "status": "needs_review",
                    "summary": {"passed": 0, "failed": 0, "needs_review": 0},
                    "records": [],
                },
                "summary": {
                    "total_steps": 0,
                    "assigned_steps": 0,
                    "unassigned_steps": 0,
                    "completed_steps": 0,
                    "failed_steps": 0,
                },
            }
            if state.get("approval_items"):
                report["approval_request"] = state["approval_items"]
        report["status"] = status
        report["supervisor"] = {
            "review_cycles": state.get("review_cycles", 0),
            "max_review_cycles": self.max_review_cycles,
            "decisions": state.get("decisions", []),
            "thread_id": state["thread_id"],
        }
        report["thread_id"] = state["thread_id"]
        try:
            from agents.governance_agent import GovernanceDeepAgent
            GovernanceDeepAgent().record_activity(
                agent_name=self.name,
                task=state.get("task", ""),
                decision=status,
                findings=[d.get("reason", "") for d in (state.get("decisions") or []) if isinstance(d, dict)],
            )
        except Exception:
            pass
        self._emit_progress({
            "type": "task_finished",
            "result": report,
            "thread_id": state["thread_id"],
        })
        return {"report": report}

    @staticmethod
    def _route_after_plan(state: _SupervisorState) -> str:
        return "risk_gate" if state.get("status") == "planned" else "finalize"

    @staticmethod
    def _route_after_risk_gate(state: _SupervisorState) -> str:
        return "delegate" if state.get("approval_granted") else "finalize"

    @staticmethod
    def _route_after_review(state: _SupervisorState) -> str:
        return "repair" if state.get("next_action") == "repair" else "finalize"

    def _build_graph(self):
        workflow = StateGraph(_SupervisorState)
        workflow.add_node("plan", self._plan_node)
        workflow.add_node("risk_gate", self._risk_gate_node)
        workflow.add_node("delegate", self._delegate_node)
        workflow.add_node("execute", self._execute_node)
        workflow.add_node("supervise", self._supervisor_node)
        workflow.add_node("repair", self._repair_node)
        workflow.add_node("finalize", self._finalize_node)
        workflow.add_edge(START, "plan")
        workflow.add_conditional_edges(
            "plan",
            self._route_after_plan,
            {"risk_gate": "risk_gate", "finalize": "finalize"},
        )
        workflow.add_conditional_edges(
            "risk_gate",
            self._route_after_risk_gate,
            {"delegate": "delegate", "finalize": "finalize"},
        )
        workflow.add_edge("delegate", "execute")
        workflow.add_edge("execute", "supervise")
        workflow.add_conditional_edges(
            "supervise",
            self._route_after_review,
            {"repair": "repair", "finalize": "finalize"},
        )
        workflow.add_edge("repair", "execute")
        workflow.add_edge("finalize", END)
        return workflow.compile(checkpointer=self.thread_checkpointer)

    def _graph_report(self, state: dict[str, Any], thread_id: str) -> dict[str, Any]:
        report = state.get("report")
        if isinstance(report, dict):
            return report
        if state.get("__interrupt__"):
            interrupt_item = state["__interrupt__"][0]
            request = getattr(interrupt_item, "value", None)
            return {
                "agent": self.name,
                "task": state.get("task", ""),
                "status": "awaiting_approval",
                "plan": state.get("plan"),
                "approval_request": request,
                "thread_id": thread_id,
                "supervisor": {
                    "review_cycles": state.get("review_cycles", 0),
                    "max_review_cycles": self.max_review_cycles,
                    "decisions": state.get("decisions", []),
                    "thread_id": thread_id,
                },
            }
        return {
            "agent": self.name,
            "task": state.get("task", ""),
            "status": state.get("status", "needs_review"),
            "error": state.get("error"),
            "plan": state.get("plan"),
            "thread_id": thread_id,
        }

    def run(
        self,
        task: str,
        context: dict[str, Any] | None = None,
        *,
        thread_id: str | None = None,
    ) -> dict[str, Any]:
        """Run a supervised workflow and checkpoint it under a stable thread ID."""
        from agents.governance_agent import review_security_report
        review = review_security_report(task, context=context)
        if review is not None:
            return review
        initial_context = dict(context or {})
        # Never let caller-supplied context broaden the request's tool scope.
        initial_context["_authorization_request"] = task
        thread_id = thread_id or str(uuid.uuid4())
        state = self.graph.invoke(
            {
                "task": task,
                "planning_request": task,
                "context": initial_context,
                "thread_id": thread_id,
                "review_cycles": 0,
                "max_review_cycles": self.max_review_cycles,
                "repair_targets": [],
                "decisions": [],
            },
            config={"configurable": {"thread_id": thread_id}},
        )
        return self._graph_report(state, thread_id)

    def resume(self, thread_id: str, approved: bool) -> dict[str, Any]:
        """Resume a checkpointed workflow paused at a direct user-approval gate."""
        if not isinstance(thread_id, str) or not thread_id.strip():
            raise ValueError("thread_id must be a non-empty string.")
        if not isinstance(approved, bool):
            raise TypeError("approved must be a bool.")
        state = self.graph.invoke(
            Command(resume={"approved": approved}),
            config={"configurable": {"thread_id": thread_id}},
        )
        return self._graph_report(state, thread_id)

    def _run_plan(
        self,
        task: str,
        context: dict[str, Any] | None = None,
        plan: TaskPlan | None = None,
        delegation: DelegationResult | None = None,
    ) -> dict[str, Any]:
        """Execute a validated plan once, returning execution and verification evidence."""
        initial_context = dict(context or {})
        # Never let caller-supplied context broaden the request's tool scope.
        initial_context["_authorization_request"] = task
        if plan is None:
            plan = self.planner.create_plan(task)
        plan_data = plan.model_dump()

        if delegation is None:
            delegation = self.delegator.delegate(plan)

        assignments = [
            {
                "step_number": assignment.step_number,
                "description": assignment.description,
                "action": assignment.action,
                "agent_name": assignment.agent_name,
                "capability": assignment.capability,
                "depends_on": assignment.depends_on,
                "expected_outputs": assignment.expected_outputs,
                "acceptance_criteria": assignment.acceptance_criteria,
            }
            for assignment in delegation.assignments
        ]

        # 3. Execution (DAG wave parallelism when dependencies are declared, else legacy parallel/sequential)
        has_dag_deps = any(getattr(a, "depends_on", None) for a in delegation.assignments)
        if has_dag_deps and hasattr(self.dispatcher, "dispatch_dag"):
            from core.shared_context import SharedContext
            dispatch_result = self.dispatcher.dispatch_dag(
                delegation.assignments,
                shared_context=SharedContext(initial_context),
            )
        else:
            can_parallel = (
                len(delegation.assignments) > 1
                and all(a.action in {"research", "analyze_data"} for a in delegation.assignments)
            )
            dispatch_result = self.dispatcher.dispatch(
                delegation.assignments,
                context=initial_context,
                progress_callback=self._emit_progress,
                parallel=can_parallel,
            )

        execution_records = [
            {
                "step_number": record.step_number,
                "agent_name": record.agent_name,
                "task": record.task,
                "action": next(
                    assignment.action
                    for assignment in delegation.assignments
                    if assignment.step_number == record.step_number
                ),
                "status": record.status,
                "output": record.output,
                "error": record.error,
                "recovery": record.recovery,
            }
            for record in dispatch_result.records
        ]

        # 4. Verification
        verification_records = []

        for record in execution_records:
            evaluation = self.evaluator.evaluate(
                task=record["task"],
                output=record["output"],
                execution_status=record["status"],
                evidence=(
                    record["output"].get("tool_evidence", [])
                    if isinstance(record["output"], dict)
                    else []
                ),
                action=record["action"],
            )

            verification_records.append({
                "step_number": record["step_number"],
                "agent_name": record["agent_name"],
                "action": record["action"],
                **evaluation.to_dict(),
            })

        verification_counts = {
            "passed": sum(r["status"] == "passed" for r in verification_records),
            "failed": sum(r["status"] == "failed" for r in verification_records),
            "needs_review": sum(r["status"] == "needs_review" for r in verification_records),
        }

        if verification_records and verification_counts["passed"] == len(verification_records):
            verification_status = "passed"
        elif verification_counts["failed"] > 0:
            verification_status = "failed"
        else:
            verification_status = "needs_review"

        verification_report = {
            "status": verification_status,
            "summary": verification_counts,
            "records": verification_records,
        }
        self._emit_progress({"type": "verification", "result": verification_report})

        # 5. Overall status
        completed_count = len(dispatch_result.succeeded)
        failed_count = len(dispatch_result.failed)
        unassigned_count = len(delegation.unassigned)
        total_steps = len(plan.steps)

        if (
            completed_count == total_steps
            and failed_count == 0
            and unassigned_count == 0
        ):
            overall_status = (
                "completed" if verification_status == "passed"
                else verification_status
            )
        elif completed_count > 0:
            overall_status = "partial"
        elif (
            unassigned_count > 0
            and failed_count == 0
            and all(
                str(item.get("action", "")).strip().lower() == "unsupported"
                for item in delegation.unassigned
            )
        ):
            overall_status = "unsupported"
        else:
            overall_status = "failed"

        # 5. Structured report
        report = {
            "agent": self.name,
            "task": task,
            "status": overall_status,
            "plan": plan_data,
            "assignments": assignments,
            "unassigned": delegation.unassigned,
            "execution": execution_records,
            "verification": verification_report,
            "summary": {
                "total_steps": total_steps,
                "assigned_steps": len(delegation.assignments),
                "unassigned_steps": unassigned_count,
                "completed_steps": completed_count,
                "failed_steps": failed_count,
            },
        }
        critique = self.critic.critique_execution(plan, report)
        report["critic"] = critique
        if report["status"] == "completed" and not critique["passed"]:
            report["status"] = "needs_review"
        return report

def _scoped_arani_agent(allowed_tools, options):
    from core.agent import AraniAgent

    opts = dict(options or {})
    role = opts.pop("role", None)
    agent_store = opts.pop("agent_store", None)
    try:
        return AraniAgent(
            allowed_tools=allowed_tools,
            role=role,
            agent_store=agent_store,
            **opts,
        )
    except TypeError:
        try:
            return AraniAgent(allowed_tools=allowed_tools, role=role, **opts)
        except TypeError:
            return AraniAgent(allowed_tools=allowed_tools, **opts)
