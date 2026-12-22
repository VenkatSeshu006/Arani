"""Tests for Phase 2 (Budget + Lanes) and Phase 3 (GovernanceMiddleware)."""

from __future__ import annotations

import json
import pytest

from core.agent_dispatcher import AgentDispatcher
from core.agent_registry import AgentRegistry
from core.budget import Budget
from core.governance_middleware import GovernanceMiddleware
from core.router import AraniRouter
from core.task_delegator import TaskDelegator
from core.planner import PlanStep, TaskPlan


def test_router_assigns_lanes_l0_to_l4():
    class DummyLLM:
        def generate(self, **kw):
            return '{"intent": "TASK", "reason": "multi-step"}'

    router = AraniRouter(llm=DummyLLM())
    assert router.classify("hi")["lane"] == "L0"
    assert router.classify("search for python 3.13 release")["lane"] == "L1"
    assert router.classify("research quantum error correction in detail")["lane"] == "L2"
    assert router.classify("Write a Python function fibonacci(n)")["lane"] == "L3"
    assert router.classify("refactor the billing module across files")["lane"] == "L4"


def test_budget_child_sharing_and_deep_agent_gating():
    b_l3 = Budget.for_lane("L3", agent_mode="local-lite")
    assert b_l3.allow_deep_agent("deep_engineer") is False

    b_l4 = Budget.for_lane("L4", agent_mode="local-lite")
    assert b_l4.allow_deep_agent("deep_engineer") is True
    assert b_l4.consume_call() is True
    child = b_l4.child_budget(0.5)
    assert child.max_llm_calls <= b_l4.remaining_calls()
    assert child.max_seconds <= b_l4.remaining_seconds() + 0.1

    reg = AgentRegistry()
    reg.register("deep_engineer", "Deep", ["deep_engineering"], lambda t, c: {"status": "completed"})
    reg.register("DeveloperAgent", "Dev", ["development"], lambda t, c: {"status": "completed"})
    plan = TaskPlan(
        task_title="T",
        goal="G",
        steps=[PlanStep(step_number=1, description="Fix bug", action="deep_engineering")],
    )
    delegated = TaskDelegator(reg).delegate(plan, budget=b_l3)
    assert delegated.assignments[0].agent_name == "DeveloperAgent"


def test_governance_middleware_hooks_zero_llm_calls():
    mw = GovernanceMiddleware(policies={"blocked_agents": ["bad_agent"], "require_approval_for_high_risk": True})
    assert mw.pre_dispatch("bad_agent", "hello").allowed is False
    assert mw.pre_dispatch("DeveloperAgent", "rm -rf /tmp/x").allowed is False
    assert mw.pre_dispatch("DeveloperAgent", "rm -rf /tmp/x", context={"approved_high_risk": True}).allowed is True

    exhausted = Budget(max_seconds=10, max_llm_calls=1, llm_calls_used=1)
    assert mw.pre_dispatch("DeveloperAgent", "inspect", budget=exhausted).allowed is False
    assert mw.post_step("DeveloperAgent", "read_file", "blocked_loop").allowed is False
    assert mw.pre_finish("DeveloperAgent", verified=False).allowed is False
    assert mw.pre_finish("DeveloperAgent", verified=True).allowed is True

    reg = AgentRegistry()
    reg.register("bad_agent", "Blocked", ["development"], lambda t, c: {"status": "completed"})
    dispatcher = AgentDispatcher(reg, max_retries=0, enable_fallback=False, middleware=mw)
    res = dispatcher.dispatch(
        TaskDelegator(reg).delegate(
            TaskPlan(task_title="T", goal="G", steps=[PlanStep(step_number=1, description="do", action="implementation")])
        ).assignments
    )
    assert res.records[0].status == "failed"
    assert "blocked by policy" in (res.records[0].error or "")


def test_deep_agents_planner_cache_and_guidance_cap(tmp_path):
    from agents.deep_engineering_agent import DeepEngineeringAgent
    from agents.deep_research_agent import DeepResearchAgent
    from core.harness_learning import ExperienceLibrary
    from core.planner import AraniPlanner

    # Phase 4: DeepEngineeringAgent child budget + credited_stages
    class FakeDev:
        def run(self, task, ctx):
            return {"status": "completed", "budget": ctx.get("budget")}

    class FakeTester:
        def run(self, task, ctx):
            return {"status": "completed"}

    eng = DeepEngineeringAgent(developer=FakeDev(), tester=FakeTester(), max_attempts=2)
    rep = eng.run("fix bug", context={"budget": Budget.for_lane("L4", agent_mode="local-lite")})
    assert rep["status"] == "completed"
    assert "implement" in rep["credited_stages"]
    assert rep["attempts"] == 1

    # Phase 5: DeepResearchAgent parallel retrieval & local-lite max_iterations=1
    queries = []

    class FakeWF:
        def research_topic_ai(self, q, max_sources=3):
            queries.append(q)
            return {"synthesis_performed": True, "success": True, "report": f"R:{q}", "sources": []}

    res_agent = DeepResearchAgent(workflow=FakeWF(), max_iterations=3)
    res_rep = res_agent.run("alpha and beta", context={"budget": Budget.for_lane("L2", agent_mode="local-lite")})
    assert set(queries) == {"alpha", "beta"}
    assert res_rep["iterations"] == 1

    # Phase 6: AraniPlanner cache hits without calling LLM twice
    AraniPlanner._PLAN_CACHE.clear()
    llm_calls = []

    class OneShotLLM:
        def generate(self, **kw):
            llm_calls.append(1)
            return json.dumps({
                "task_title": "Custom",
                "goal": "Custom",
                "steps": [{"step_number": 1, "description": "Do it", "action": "inspect"}],
            })

    planner = AraniPlanner(OneShotLLM())
    p1 = planner.create_plan("Unique custom task xyz")
    p2 = planner.create_plan("Unique custom task xyz")
    assert len(llm_calls) == 1
    assert p1.task_title == p2.task_title

    # Phase 8: ExperienceLibrary guidance capped at <= 600 chars
    lib = ExperienceLibrary(tmp_path / "lib")
    for i in range(4):
        lib.record_experience("coding", f"t{i}", cue="c" * 120, lesson="l" * 120, evidence="e" * 80)
    assert len(lib.retrieve_guidance(domain="coding", query="c", limit=3, max_chars=600)) <= 600
