"""Deep Research & Verification Agent — multi-step cyclic LangGraph research workflow."""

from __future__ import annotations

from typing import Any, TypedDict
import uuid

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from agents.base_agent import BaseAgent
from core.observability import trace_run
from tools.research_workflow import ResearchWorkflow


class _DeepResearchState(TypedDict, total=False):
    task: str
    sub_queries: list[str]
    iteration: int
    max_iterations: int
    findings: list[dict[str, Any]]
    sources: list[dict[str, Any]]
    quality_warnings: list[str]
    has_gaps: bool
    report: dict[str, Any]


class DeepResearchAgent(BaseAgent):
    """Iterative LangGraph research agent that decomposes queries, retrieves, checks gaps, and synthesizes."""

    name = "deep_researcher"
    description = (
        "Deep research agent using a multi-step LangGraph loop to decompose queries, "
        "retrieve sources in parallel, check evidence gaps, and synthesize cited reports."
    )
    capabilities = [
        "deep_research",
        "query_decomposition",
        "evidence_synthesis",
        "citation_verification",
    ]
    ALLOWED_TOOLS = [
        "web_search",
        "fetch_webpage",
        "research_topic",
        "research_topic_ai",
        "render_webpage",
    ]

    def __init__(self, workflow: ResearchWorkflow | None = None, max_iterations: int = 2):
        super().__init__(
            name=self.name,
            description=self.description,
            capabilities=self.capabilities,
        )
        self.workflow = workflow
        self.max_iterations = max(1, int(max_iterations))
        self._checkpointer = MemorySaver()
        self.graph = self._build_graph()

    def _get_workflow(self) -> ResearchWorkflow:
        if self.workflow is None:
            self.workflow = ResearchWorkflow(deep_audit=False)
        return self.workflow

    def _decompose_node(self, state: _DeepResearchState) -> dict[str, Any]:
        task = state.get("task", "").strip()
        parts = [p.strip() for p in task.split(" and ") if p.strip()] if " and " in task.lower() else []
        sub_queries = parts[:3] if len(parts) > 1 else [task]
        return {
            "sub_queries": sub_queries,
            "iteration": 0,
            "max_iterations": state.get("max_iterations", self.max_iterations),
            "findings": [],
            "sources": [],
            "quality_warnings": [],
        }

    def _retrieve_node(self, state: _DeepResearchState) -> dict[str, Any]:
        from concurrent.futures import ThreadPoolExecutor

        iteration = int(state.get("iteration", 0))
        sub_queries = state.get("sub_queries") or [state.get("task", "")]
        wf = self._get_workflow()
        # Parallelize I/O retrieval across sub-queries on iteration 0.
        if iteration == 0 and len(sub_queries) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(sub_queries))) as pool:
                batch = list(pool.map(lambda q: (q, wf.research_topic_ai(q, max_sources=3)), sub_queries))
        else:
            query = sub_queries[min(iteration, len(sub_queries) - 1)]
            batch = [(query, wf.research_topic_ai(query, max_sources=3))]

        findings = list(state.get("findings") or [])
        seen_urls = {s.get("url") for s in (state.get("sources") or []) if s.get("url")}
        sources = list(state.get("sources") or [])
        warnings = list(state.get("quality_warnings") or [])
        for query, result in batch:
            findings.append({"query": query, **result})
            for src in result.get("sources") or []:
                if src.get("url") and src["url"] not in seen_urls:
                    seen_urls.add(src["url"])
                    sources.append(src)
            warnings.extend(result.get("quality_warnings") or [])

        return {
            "iteration": iteration + 1,
            "findings": findings,
            "sources": sources,
            "quality_warnings": warnings,
        }

    def _evaluate_gaps_node(self, state: _DeepResearchState) -> dict[str, Any]:
        iteration = int(state.get("iteration", 0))
        max_iter = int(state.get("max_iterations", self.max_iterations))
        sub_queries = state.get("sub_queries") or []
        findings = state.get("findings") or []
        last_ok = bool(findings and findings[-1].get("synthesis_performed"))
        has_more_queries = iteration < len(sub_queries)
        has_gaps = (has_more_queries or not last_ok) and iteration < max_iter
        return {"has_gaps": has_gaps}

    @staticmethod
    def _route_after_eval(state: _DeepResearchState) -> str:
        return "retrieve" if state.get("has_gaps") else "synthesize"

    def _synthesize_node(self, state: _DeepResearchState) -> dict[str, Any]:
        findings = state.get("findings") or []
        reports = [f.get("report", "") for f in findings if f.get("report")]
        combined = "\n\n---\n\n".join(reports) if reports else "No research synthesis was produced."
        any_performed = any(f.get("synthesis_performed") for f in findings)
        all_supported = bool(findings) and all(f.get("success") for f in findings)
        return {
            "report": {
                "agent": self.name,
                "status": "completed" if any_performed else "failed",
                "task": state.get("task", ""),
                "iterations": state.get("iteration", 0),
                "sub_queries": state.get("sub_queries") or [],
                "sources": state.get("sources") or [],
                "report": combined,
                "all_supported": all_supported,
                "quality_warnings": list(dict.fromkeys(state.get("quality_warnings") or [])),
            }
        }

    def _build_graph(self):
        workflow = StateGraph(_DeepResearchState)
        workflow.add_node("decompose", self._decompose_node)
        workflow.add_node("retrieve", self._retrieve_node)
        workflow.add_node("evaluate_gaps", self._evaluate_gaps_node)
        workflow.add_node("synthesize", self._synthesize_node)
        workflow.add_edge(START, "decompose")
        workflow.add_edge("decompose", "retrieve")
        workflow.add_edge("retrieve", "evaluate_gaps")
        workflow.add_conditional_edges(
            "evaluate_gaps",
            self._route_after_eval,
            {"retrieve": "retrieve", "synthesize": "synthesize"},
        )
        workflow.add_edge("synthesize", END)
        return workflow.compile(checkpointer=self._checkpointer)

    @trace_run("DeepResearchAgent.run", run_type="chain")
    def run(self, task: str, context: dict[str, Any] | None = None) -> dict[str, Any]:
        from agents.governance_agent import review_security_report
        review = review_security_report(task, context=context)
        if review is not None:
            return review
        ctx = dict(context or {})
        ctx.setdefault(
            "paperclip_ops_protocol",
            "Goal -> Single-Owner Ticket -> Role Delegation -> Budget Guard -> "
            "Heartbeat Schedule -> Independent Review Gate.",
        )
        thread_id = str(ctx.get("thread_id") or uuid.uuid4())
        from core.budget import Budget
        b = Budget.from_context(ctx)
        default_iter = 1 if (b is not None and b.agent_mode == "local-lite") else self.max_iterations
        state = self.graph.invoke(
            {
                "task": task,
                "max_iterations": int(ctx.get("max_iterations", default_iter)),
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
