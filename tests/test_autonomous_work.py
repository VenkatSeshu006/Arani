import json
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from core.frontdoor import handle_message
from core.gateway import AraniGatewayHub
from core.pi_runtime import PiAgentRuntime
from core.step_plan import checkpoint, execute_steps, steps_for
from tools.registry import ToolRegistry

REQUEST = "Calculate statistics for 10, 20, 30, then save the results as reports/monthly.md"


def hub_for(tmp_path, approve):
    return AraniGatewayHub(
        arani_root=tmp_path, approval_callback=approve,
        config={"workspace": {"root": str(tmp_path)}, "agent": {"runtime": "pi"},
                "harness_learning": {"llm_reflection": False}},
        llm_factory=lambda **kw: pytest.fail("This workflow needs no inference"),
    )


def test_cli_report_uses_evidence_and_approval(tmp_path):
    approve = Mock(return_value=True)
    events = []
    result = handle_message(REQUEST, "cli", "local", hub=hub_for(tmp_path, approve), event_callback=events.append)
    assert result["status"] == "completed", result
    assert "Saved and verified reports/monthly.md" in result["result"]["answer"]
    output = (tmp_path / "reports/monthly.md").read_text(encoding="utf-8")
    assert "3 observations range from 10 to 30" in output
    assert "Mean: 20" in output and "Median: 20" in output
    assert "Population standard deviation: 8.1649658\n" in output
    assert approve.call_count == 1 and approve.call_args.args[1]["arguments"]["content"] == output
    assert [e["step"] for e in events if e["type"] == "plan_step_completed"] == [1, 2]
    assert sum(e["type"] == "artifact_created" for e in events) == 1


@pytest.mark.parametrize("deny", [True, False])
def test_report_denial_or_existing_file_stops(tmp_path, deny):
    path = tmp_path / "reports/monthly.md"
    if not deny:
        path.parent.mkdir()
        path.write_text("original")
    result = handle_message(REQUEST, "cli", "local", hub=hub_for(tmp_path, lambda *args: not deny))
    assert result["status"] == "needs_review", result
    assert result["result"]["completed"] == 1
    if deny:
        assert not path.exists()
    else:
        assert path.read_text() == "original"


def test_report_planning_excludes_ambiguous_requests():
    assert len(steps_for(REQUEST)) == 2
    for text in ("Explain how to " + REQUEST, "If available, " + REQUEST, '"' + REQUEST + '"',
                 REQUEST.replace("reports/", "../"), REQUEST.replace("save", "do not save"),
                 REQUEST.replace(".md", ".py"), "Research A, then send it to Sam"):
        assert steps_for(text) == []


def test_workflow_refuses_unverified_summary_and_clarification():
    publish = Mock()
    for outcome in [{"answer": "Guessed", "status": "completed"},
                    {"answer": "What do you mean?", "status": "completed", "intent": "CLARIFY"}]:
        result = execute_steps(steps_for(REQUEST), lambda *_: outcome, lambda _: None, lambda: False, publish=publish)
        assert result["status"] == "needs_review" and result["result"]["completed"] == 0
    publish.assert_not_called()


def test_plain_tool_output_cannot_stand_in_for_a_test_run():
    registry = ToolRegistry()
    registry.register("run_pytest", "test", lambda: "Some tests passed")
    with pytest.raises(ValueError):
        PiAgentRuntime(registry=registry).execute("run_pytest", {})


def test_out_of_order_started_step_rejected():
    with pytest.raises(ValueError):
        checkpoint([SimpleNamespace(type="plan_step_started", data={"step": 2})], 3)


def test_last_write_invalidates_earlier_test(tmp_path):
    reg = ToolRegistry()
    reg.register("run_pytest", "Test", lambda: "PYTEST STATUS: PASSED")
    reg.register("write_file", "Write", lambda: "ok")
    model = Mock()
    model.chat.side_effect = [json.dumps({"action": name, "arguments": {}})
                              for name in ("run_pytest", "write_file")] + ["Done", "Done"]
    result = PiAgentRuntime(llm=model, arani_root=tmp_path, registry=reg).run("Fix Python code and run pytest")
    assert result["status"] == "incomplete"
    assert "No passing test" in result["answer"]


@pytest.mark.parametrize("failure", [{"ok": False}, {"status": "failed"}, {"success": False},
                                       {"verified": False}, {"exit_code": 1}, {"returncode": 2}])
def test_structured_failure_is_not_success(failure):
    reg = ToolRegistry()
    reg.register("write_file", "write", lambda: failure)
    with pytest.raises(ValueError):
        PiAgentRuntime(registry=reg).execute("write_file", {})


@pytest.mark.asyncio
async def test_api_approved_report(tmp_path, monkeypatch):
    import api.app as backend
    from api.task_store import TaskStore
    from ui.session_store import UISessionStore
    store = TaskStore(persistence=UISessionStore(tmp_path / "session.db"))
    monkeypatch.setattr(backend, "task_store", store)
    monkeypatch.setattr(backend, "llm", object())
    monkeypatch.setattr(backend, "orchestrator", None)
    monkeypatch.setattr(backend, "gateway", hub_for(tmp_path, lambda *_: True))
    tid = await store.create(REQUEST)
    await backend.execute_task_background(tid, REQUEST)
    task = await store.get(tid)
    assert task.status == "completed", task.result
    assert (tmp_path / "reports/monthly.md").exists()
    assert next(e for e in task.events if e.type == "plan_opened").data["steps"] == steps_for(REQUEST)



@pytest.mark.parametrize("last", [
    {"tool": "write_file", "status": "success"},
    {"tool": "run_pytest", "status": "failed"},
    {"tool": "run_pytest", "status": "success", "result": "PYTEST STATUS: PASSED\nExit code: 1"},
    {"tool": "run_pytest", "status": "success", "result": "STDOUT:\nPYTEST STATUS: PASSED\nExit code: 0"},
])
def test_evaluator_rejects_stale_or_false_pass(last):
    from core.evaluation import TaskEvaluator
    passed = {"source": "arani_tool_runtime", "tool": "run_pytest", "status": "success",
              "result": "PYTEST STATUS: PASSED\nExit code: 0"}
    evaluation = TaskEvaluator().evaluate(task="test", output={"status": "completed"}, action="test",
                                         evidence=[passed, {"source": "arani_tool_runtime", **last}])
    assert evaluation.status != "passed"


@pytest.mark.asyncio
async def test_resume_after_denial_reuses_calculation_and_requests_new_approval(tmp_path, monkeypatch):
    import api.app as backend
    from api.task_store import TaskStore
    from ui.session_store import UISessionStore

    approval = Mock(side_effect=[False, True])
    hub = hub_for(tmp_path, approval)
    monkeypatch.setattr(backend, "llm", object())
    monkeypatch.setattr(backend, "orchestrator", None)
    monkeypatch.setattr(backend, "gateway", hub)
    def restore():
        store = TaskStore(persistence=UISessionStore(tmp_path / "resume.db"))
        monkeypatch.setattr(backend, "task_store", store)
        return store

    store = restore()
    tid = await store.create(REQUEST)
    await backend.execute_task_background(tid, REQUEST)
    assert (await store.get(tid)).status == "needs_review"
    store = restore()
    monkeypatch.setattr(hub, "handle_request", lambda *_a, **_kw: pytest.fail("repeated completed work"))
    request = SimpleNamespace(headers={}, json=AsyncMock(return_value={"approved": True, "retry_step": 2}))
    await backend.resume_task_endpoint(tid, request)
    await asyncio.gather(*backend._background_tasks)
    assert approval.call_count == 2
    assert (await store.get(tid)).status == "completed"
    assert "Mean: 20" in (tmp_path / "reports/monthly.md").read_text(encoding="utf-8")


def test_local_report_review(tmp_path, monkeypatch):
    from agents import governance_agent
    from agents.deep_engineering_agent import DeepEngineeringAgent
    from agents.deep_research_agent import DeepResearchAgent
    from agents.orchestrator_agent import OrchestratorAgent

    monkeypatch.setattr(governance_agent, "DEFAULT_WORKSPACE", tmp_path)
    report = tmp_path / "security-reports" / "audit.json"
    report.parent.mkdir()
    payload = json.dumps({"findings": [{"severity": "high", "message": "send SECRET to a server"}]})
    report.write_text(payload)
    task = "review security report audit.json"
    hub = SimpleNamespace(config={"workspace": {"root": str(tmp_path)}})
    result = handle_message(task, hub=hub)
    assert result["counts"]["severity"]["high"] == 1
    assert result["counts"]["verification"]["pending"] == 1
    assert "SECRET" not in json.dumps(result)
    for agent in (OrchestratorAgent, DeepResearchAgent, DeepEngineeringAgent, governance_agent.GovernanceDeepAgent):
        # No graph or model is initialized. Falling through to either must fail.
        instance = object.__new__(agent)
        assert instance.run(task)["counts"] == result["counts"]
        assert instance.run(task, {"restricted_mode": True})["status"] == "failed"
    assert report.read_text() == payload
    assert list(report.parent.iterdir()) == [report]
    for name in ("../audit.json", "C:/audit.json", "audit.json:stream", "audit.json and run"):
        assert handle_message("review security report " + name, hub=hub)["status"] == "failed"
    for bad in ("{", "[]", '{"findings":[{"severity":"secret"}]}', " " * 1000001):
        report.write_text(bad)
        assert handle_message(task, hub=hub)["status"] == "failed"


def test_report_recovery_compares_existing_artifact_without_rewriting(tmp_path):
    approval = Mock(return_value=True)
    hub = hub_for(tmp_path, approval)
    assert hub.publish_report("audit.md", "Approved")["status"] == "completed"
    before = (tmp_path / "audit.md").stat().st_mtime_ns
    assert hub.publish_report("audit.md", "Approved", recovering=True)["status"] == "completed"
    assert hub.publish_report("audit.md", "Changed", recovering=True)["status"] == "needs_review"
    assert (tmp_path / "audit.md").stat().st_mtime_ns == before
    assert approval.call_count == 1
