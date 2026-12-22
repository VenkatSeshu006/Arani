"""Governance & Supervision Deep Agent — manages and governs all Arani agents."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import os
import re
import sqlite3
from typing import Any, TypedDict
import uuid

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from agents.base_agent import BaseAgent
from core.observability import trace_run
from core.supervisor_policy import classify_plan_risks


DEFAULT_WORKSPACE = Path(__file__).resolve().parents[1] / "workspace/projects"


def review_security_report(task: str, workspace: Path | None = None, context=None) -> dict | None:
    """Read one local JSON report and return only fixed vocabulary and counts."""
    prefix = "review security report"
    if not task.lower().startswith(prefix):
        return None
    failure = {"status": "failed", "answer": "Expected a local security report with valid findings."}
    name = task[len(prefix):].strip()
    workspace = workspace or DEFAULT_WORKSPACE
    ctx = context or {}
    if ctx.get("restricted_mode") or ctx.get("origin_channel") or ctx.get("channel", "cli") != "cli":
        return failure
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}[.]json", name):
        return failure
    severity = dict.fromkeys(("critical", "high", "medium", "low", "info"), 0)
    remediation = dict.fromkeys(("open", "fixed", "accepted"), 0)
    verification = dict.fromkeys(("passed", "failed", "pending"), 0)
    try:
        directory = workspace / "security-reports"
        path = directory / name
        if ((os.name == "nt" and os.path.isreserved(name))
                or directory.is_symlink() or directory.is_junction() or path.is_symlink()
                or path.resolve().parent != workspace.resolve() / "security-reports"
                or not path.is_file()):
            return failure
        with path.open("rb") as stream:
            raw = stream.read(1_000_001)
        if len(raw) > 1_000_000:
            return failure
        report = json.loads(raw.decode("utf-8"))
        rows = report.get("findings") if isinstance(report, dict) else None
        if not isinstance(rows, list) or len(rows) > 5000:
            return failure
        for row in rows:
            if not isinstance(row, dict):
                return failure
            severity[row["severity"]] += 1
            remediation[row.get("remediation", "open")] += 1
            verification[row.get("verification", "pending")] += 1
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        return failure
    counts = {"severity": severity, "remediation": remediation, "verification": verification}
    return {"status": "completed", "answer": f"{len(rows)} reported findings. " + json.dumps(counts),
            "counts": counts}


class _GovernanceState(TypedDict, total=False):
    task: str
    target_agent: str
    context: dict[str, Any]
    plan: dict[str, Any]
    policies: dict[str, Any]
    findings: list[str]
    risk_items: list[dict[str, Any]]
    decision: str
    approved: bool
    report: dict[str, Any]


class GovernanceDeepAgent(BaseAgent):
    """LangGraph deep agent that governs, audits, and enforces policies across all Arani agents."""

    name = "governance_supervisor"
    description = (
        "Deep governance agent that manages, audits, and enforces policies, budgets, "
        "risk gates, and tool boundaries across all Arani agents."
    )
    capabilities = [
        "agent_governance",
        "policy_enforcement",
        "activity_audit",
        "risk_classification",
        "budget_control",
    ]
    ALLOWED_TOOLS = [
        "list_files",
        "read_file",
        "analyze_codebase",
        "project_health_snapshot",
    ]

    DEFAULT_POLICIES: dict[str, Any] = {
        "max_steps_per_agent": 15,
        "max_repair_cycles": 3,
        "blocked_agents": [],
        "require_approval_for_high_risk": True,
    }

    def __init__(self, db_path: str | Path | None = None):
        super().__init__(
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
        )
        arani_root = Path(__file__).resolve().parents[1]
        self.db_path = Path(db_path) if db_path else (arani_root / "data" / "arani_governance.sqlite3")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._policies = dict(self.DEFAULT_POLICIES)
        self._checkpointer = MemorySaver()
        self.graph = self._build_graph()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(str(self.db_path))

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS governance_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    task TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    findings_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def record_activity(
        self,
        agent_name: str,
        task: str,
        decision: str,
        findings: list[str] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO governance_events (created_at, agent_name, task, decision, findings_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    datetime.now(timezone.utc).isoformat(),
                    agent_name,
                    task[:500],
                    decision,
                    json.dumps(findings or []),
                ),
            )
            conn.commit()

    def set_policy(self, **overrides: Any) -> dict[str, Any]:
        for key, value in overrides.items():
            if key in self._policies:
                self._policies[key] = value
        return dict(self._policies)

    def get_governance_status(self, limit: int = 20) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT created_at, agent_name, task, decision, findings_json "
                "FROM governance_events ORDER BY id DESC LIMIT ?",
                (max(1, min(int(limit), 100)),),
            ).fetchall()
        events = [
            {
                "created_at": r[0],
                "agent_name": r[1],
                "task": r[2],
                "decision": r[3],
                "findings": json.loads(r[4] or "[]"),
            }
            for r in rows
        ]
        return {
            "agent": self.name,
            "policies": dict(self._policies),
            "recent_events": events,
            "total_recent": len(events),
        }

    def _inspect_activity_node(self, state: _GovernanceState) -> dict[str, Any]:
        ctx = state.get("context") or {}
        target = str(state.get("target_agent") or ctx.get("target_agent") or "orchestrator")
        plan = state.get("plan") or ctx.get("plan") or {
            "steps": [{"id": 1, "description": state.get("task", ""), "agent": target}]
        }
        return {
            "target_agent": target,
            "plan": plan,
            "policies": dict(self._policies),
            "findings": [],
        }

    def _evaluate_policies_node(self, state: _GovernanceState) -> dict[str, Any]:
        findings = list(state.get("findings") or [])
        policies = state.get("policies") or self._policies
        target = state.get("target_agent", "")
        ctx = state.get("context") or {}

        blocked = set(policies.get("blocked_agents") or [])
        if target in blocked:
            findings.append(f"Agent '{target}' is currently blocked by governance policy.")

        requested_steps = int(ctx.get("max_steps", policies["max_steps_per_agent"]) or 0)
        if requested_steps > int(policies["max_steps_per_agent"]):
            findings.append(
                f"Requested step budget ({requested_steps}) exceeds policy cap "
                f"({policies['max_steps_per_agent']})."
            )

        risk_items = classify_plan_risks(state.get("task", ""), state.get("plan") or {})
        if risk_items and policies.get("require_approval_for_high_risk", True) and not ctx.get("approved"):
            findings.append(f"Detected {len(risk_items)} high-risk operation(s) requiring approval.")

        if target in blocked or (
            requested_steps > int(policies["max_steps_per_agent"])
        ):
            decision = "blocked"
            approved = False
        elif risk_items and policies.get("require_approval_for_high_risk", True) and not ctx.get("approved"):
            decision = "requires_approval"
            approved = False
        else:
            decision = "approved"
            approved = True

        return {
            "findings": findings,
            "risk_items": risk_items,
            "decision": decision,
            "approved": approved,
        }

    def _enforce_and_record_node(self, state: _GovernanceState) -> dict[str, Any]:
        self.record_activity(
            agent_name=state.get("target_agent", "unknown"),
            task=state.get("task", ""),
            decision=state.get("decision", "approved"),
            findings=state.get("findings") or [],
        )
        return {}

    def _finalize_node(self, state: _GovernanceState) -> dict[str, Any]:
        decision = state.get("decision", "approved")
        return {
            "report": {
                "agent": self.name,
                "status": "completed" if decision == "approved" else decision,
                "approved": bool(state.get("approved", False)),
                "decision": decision,
                "target_agent": state.get("target_agent"),
                "findings": state.get("findings") or [],
                "risk_items": state.get("risk_items") or [],
                "policies": state.get("policies") or dict(self._policies),
            }
        }

    def _build_graph(self):
        workflow = StateGraph(_GovernanceState)
        workflow.add_node("inspect_activity", self._inspect_activity_node)
        workflow.add_node("evaluate_policies", self._evaluate_policies_node)
        workflow.add_node("enforce_and_record", self._enforce_and_record_node)
        workflow.add_node("finalize", self._finalize_node)
        workflow.add_edge(START, "inspect_activity")
        workflow.add_edge("inspect_activity", "evaluate_policies")
        workflow.add_edge("evaluate_policies", "enforce_and_record")
        workflow.add_edge("enforce_and_record", "finalize")
        workflow.add_edge("finalize", END)
        return workflow.compile(checkpointer=self._checkpointer)

    @trace_run("GovernanceDeepAgent.run", run_type="chain")
    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        review = review_security_report(task, context=context)
        if review is not None:
            return review
        ctx = dict(context or {})
        thread_id = str(ctx.get("thread_id") or uuid.uuid4())
        state = self.graph.invoke(
            {
                "task": task,
                "target_agent": str(ctx.get("target_agent") or "orchestrator"),
                "context": ctx,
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
