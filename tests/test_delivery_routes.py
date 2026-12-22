import json
import pytest
from tools.asset_builders import WorkspaceAssetBuilders
from tools.filesystem import AraniFilesystem
from tools.data_analysis import WorkspaceDataTools
from agents.orchestrator_agent import OrchestratorAgent
from agents.verifier_agent import VerifierAgent
from core.agent_registry import AgentRegistry
from core.frontdoor import handle_message
from core.gateway import AraniGatewayHub
from core.planner import delivery_plan
from tools.external.scout import profile_query

BOOK = "Analyze sales.xlsx and create a presentation."
PRODUCTS = "Compare products and prices, then deliver a report and slides."


def test_routes():
    assert profile_query("Look up octocat on GitHub.") == ("github", "octocat")
    assert delivery_plan("How do I analyze Excel and create slides?") is None
    assert delivery_plan("Compare products and prices") is None
    assert [s.action for s in delivery_plan(BOOK).steps] == ["analyze_data", "write", "verify"]


@pytest.mark.parametrize("prompt", [PRODUCTS, BOOK])
def test_pi_terminal_delegates_with_evidence(tmp_path, monkeypatch, prompt):
    fs = AraniFilesystem(tmp_path)
    builder = WorkspaceAssetBuilders(fs)
    reader = WorkspaceDataTools(fs)
    if prompt == BOOK:
        builder.create_xlsx_workbook("sales.xlsx", [{"name": "Sales", "rows": [["Units"], [10], [20]]}])
    value = 15
    registry = AgentRegistry()
    seen = []
    tools = {"research": ["web_search"], "analyze_data": ["calculate"],
             "write": ["create_docx_document", "extract_docx_text"]}
    def worker(task, context):
        nonlocal value
        action = context["action"]
        seen.append(action)
        if action == "verify":
            count = 4 if prompt == PRODUCTS else 2
            assert len(context["execution_results"]) == count
            result = VerifierAgent().run(task, context)
            assert len(result["verification"]["checks"]) == count
            assert result["status"] == "passed", result
            return result
        names = tools[action]
        outputs = {}
        if action == "analyze_data" and prompt == BOOK:
            summary = reader.analyze_xlsx("sales.xlsx")
            value = float(summary["sheets"][0]["columns"]["Units"]["numeric"]["average"])
            assert value == 15
            names = ["analyze_xlsx"]
            outputs[names[0]] = summary
        if action == "write" and "only the presentation" in task:
            names = ["create_pptx_presentation", "extract_pptx_text"]
            outputs[names[0]] = builder.create_pptx_presentation("out.pptx", [
                {"title": "Average", "chart": {"categories": ["Sales"], "series": {"Units": [value]}}}])
            outputs[names[1]] = reader.extract_pptx_text("out.pptx")
        elif action == "write":
            outputs[names[0]] = builder.create_docx_document("out.docx", "Report", ["Average price 15"])
            outputs[names[1]] = reader.extract_docx_text("out.docx")
        return {"status": "completed", "result": "done", "tool_evidence": [
            {"tool": name, "status": "success", "source": "arani_tool_runtime", "result": json.dumps(outputs.get(name, "checked"))}
            for name in names]}
    for name, capability in [("ResearchAgent", "research"), ("DataAgent", "data_analysis"),
                             ("WriterAgent", "writing"), ("VerifierAgent", "verification")]:
        registry.register(name, name, [capability], worker)
    hub = AraniGatewayHub(arani_root=tmp_path, config={"agent": {"runtime": "pi"},
                                                     "workspace": {"root": str(tmp_path)}})
    supervisor = OrchestratorAgent(registry=registry, checkpoint_path=tmp_path / "graph.db")
    monkeypatch.setattr(hub, "_default_orchestrator", lambda **kwargs: supervisor)
    response = handle_message(prompt, hub=hub)
    assert seen == [step.action for step in delivery_plan(prompt).steps], response
    assert response["status"] == "completed", response


def test_failed_analysis_stops_writer(tmp_path):
    registry = AgentRegistry()
    called = []
    def fail(task, context):
        called.append(context["action"])
        return {"status": "failed"}
    for name, capability in [("DataAgent", "data_analysis"), ("WriterAgent", "writing"),
                             ("VerifierAgent", "verification")]:
        registry.register(name, name, [capability], fail)
    supervisor = OrchestratorAgent(registry=registry, checkpoint_path=tmp_path / "fail.db")
    result = supervisor._run_plan(BOOK, plan=delivery_plan(BOOK))
    assert called == ["analyze_data"]
    assert result["status"] != "completed"


def test_no_execution_before_cycle_check():
    from graphlib import CycleError
    from core.agent_dispatcher import AgentDispatcher
    from core.task_delegator import TaskAssignment

    assignments = [TaskAssignment(i, "blocked", "write", "WriterAgent", "writing", [3 - i])
                   for i in (1, 2)]
    with pytest.raises(CycleError):
        AgentDispatcher(AgentRegistry()).dispatch_dag(assignments)


def test_missing_artifact_cannot_pass(tmp_path):
    evidence = [{"source": "arani_tool_runtime", "status": "success", "tool": tool,
                 "result": json.dumps({"path": "missing.docx"})}
                for tool in ["create_docx_document", "extract_docx_text"]]
    step = {"task": "write report", "step_number": 1, "action": "write", "status": "completed",
            "expected_outputs": ["Report"], "output": {"status": "completed", "tool_evidence": evidence}}
    result = VerifierAgent().run("verify", {"delivery": "test", "delivery_workspace": tmp_path,
                                            "execution_results": [step]})
    assert result["status"] == "needs_review"
