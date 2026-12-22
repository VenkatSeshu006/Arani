"""Tests for LangGraph, LangChain, LangSmith, FastAPI wiring, and the 3 Deep Agents."""

from __future__ import annotations

from unittest.mock import Mock
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage, SystemMessage

from agents.bootstrap import create_agent_registry
from agents.deep_engineering_agent import DeepEngineeringAgent
from agents.deep_research_agent import DeepResearchAgent
from agents.governance_agent import GovernanceDeepAgent
from core.langchain_bridge import AraniChatModel, registry_to_langchain_tools
from core.observability import configure_langsmith, get_observability_status, trace_run
from core.state_graph import END, START, AraniStateGraph
from tools.registry import ToolRegistry


def test_langsmith_observability_status_and_trace_run():
    status = configure_langsmith()
    assert status["langsmith_installed"] is True
    assert "tracing_active" in status
    assert get_observability_status()["project"] == "arani"

    @trace_run("unit_test_op")
    def _add(a: int, b: int) -> int:
        return a + b

    assert _add(2, 3) == 5


def test_langchain_bridge_chat_model_and_structured_tools():
    fake_llm = Mock()
    fake_llm.chat.return_value = '{"action": "echo", "arguments": {"text": "hi"}}'

    reg = ToolRegistry()
    reg.register("echo", "Echo text.", lambda text: {"echo": text}, group="core")
    lc_tools = registry_to_langchain_tools(reg, groups={"core"})
    assert len(lc_tools) == 1
    assert lc_tools[0].invoke({"text": "arani"}) == {"echo": "arani"}

    model = AraniChatModel(llm=fake_llm).bind_tools(lc_tools)
    res = model.invoke([SystemMessage(content="sys"), HumanMessage(content="say hi")])
    assert res.tool_calls
    assert res.tool_calls[0]["name"] == "echo"
    assert res.tool_calls[0]["args"] == {"text": "hi"}


def test_arani_state_graph_langgraph_bridge():
    g = AraniStateGraph()
    g.add_node("step", lambda s: {"count": s.get("count", 0) + 1})
    g.add_edge(START, "step")
    g.add_edge("step", END)
    compiled = g.compile(use_langgraph=True)
    out = compiled.invoke({"count": 1})
    assert out["count"] == 2


def test_three_deep_agents_and_registration(tmp_path):
    reg = create_agent_registry()
    names = {a.name for a in reg.list_agents()}
    assert {"governance_supervisor", "deep_researcher", "deep_engineer"} <= names

    # 1. GovernanceDeepAgent
    gov = GovernanceDeepAgent(db_path=tmp_path / "gov.sqlite3")
    ok = gov.run("List files in workspace", {"target_agent": "researcher"})
    assert ok["approved"] is True
    assert ok["decision"] == "approved"

    gov.set_policy(blocked_agents=["rogue_agent"])
    blocked = gov.run("Run rogue task", {"target_agent": "rogue_agent"})
    assert blocked["approved"] is False
    assert blocked["decision"] == "blocked"
    assert gov.get_governance_status()["total_recent"] == 2

    # 2. DeepResearchAgent
    fake_wf = Mock()
    fake_wf.research_topic_ai.return_value = {
        "success": True,
        "synthesis_performed": True,
        "report": "Finding [S1].",
        "sources": [{"id": "S1", "url": "https://example.com"}],
        "quality_warnings": [],
    }
    researcher = DeepResearchAgent(workflow=fake_wf, max_iterations=2)
    r_res = researcher.run("Compare alpha and beta")
    assert r_res["status"] == "completed"
    assert r_res["iterations"] == 2
    assert len(r_res["sources"]) == 1

    # 3. DeepEngineeringAgent (fail once -> repair -> pass)
    dev = Mock()
    dev.run.return_value = {"status": "completed", "summary": "patched"}
    tester = Mock()
    tester.run.side_effect = [
        {"status": "failed", "error": "assertion failed"},
        {"status": "passed"},
    ]
    eng = DeepEngineeringAgent(developer=dev, tester=tester, max_attempts=2)
    e_res = eng.run("Fix bug in parser")
    assert e_res["status"] == "completed"
    assert e_res["attempts"] == 2


def test_fastapi_observability_agents_governance_and_resume(monkeypatch):
    import api.app as api_app

    client = TestClient(api_app.app)
    obs = client.get("/api/v1/observability")
    assert obs.status_code == 200
    assert obs.json()["langgraph_available"] is True
    assert obs.json()["langchain_core_available"] is True

    agents_res = client.get("/api/v1/agents")
    assert agents_res.status_code == 200
    agent_names = {a["name"] for a in agents_res.json()["agents"]}
    assert {"governance_supervisor", "deep_researcher", "deep_engineer"} <= agent_names

    gov_res = client.post(
        "/api/v1/deep-agents/governance_supervisor/run",
        json={"task": "Inspect workspace", "context": {"target_agent": "researcher"}},
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert gov_res.status_code == 200
    assert gov_res.json()["approved"] is True

    # Verify /tasks/{id}/resume delegates to gateway.resume_task
    task_id = client.post(
        "/api/v1/chat",
        json={"prompt": "hi"},
        headers={"Origin": "http://127.0.0.1:5173"},
    ).json()["task_id"]
    monkeypatch.setattr(
        api_app.gateway,
        "resume_task",
        lambda tid, approved: {"intent": "TASK", "status": "completed", "result": {"ok": approved}, "thread_id": tid},
    )
    resumed = client.post(
        f"/api/v1/tasks/{task_id}/resume",
        json={"approved": True},
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "completed"


def test_deep_agents_in_execution_registry_and_task_delegator():
    from agents.bootstrap import create_execution_registry
    from core.planner import TaskPlan
    from core.task_delegator import TaskDelegator

    exec_reg = create_execution_registry()
    exec_names = {a.name for a in exec_reg.list_agents()}
    assert {"governance_supervisor", "deep_researcher", "deep_engineer"} <= exec_names

    delegator = TaskDelegator(exec_reg)
    plan = TaskPlan(
        task_title="Deep test",
        goal="Deep test",
        steps=[
            {"step_number": 1, "action": "deep_research", "description": "Deep research"},
            {"step_number": 2, "action": "deep_engineering", "description": "Deep engineering"},
            {"step_number": 3, "action": "agent_governance", "description": "Govern agents"},
        ],
    )
    delegation = delegator.delegate(plan)
    assert [a.agent_name for a in delegation.assignments] == [
        "deep_researcher",
        "deep_engineer",
        "governance_supervisor",
    ]
