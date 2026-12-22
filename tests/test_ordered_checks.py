from core.agent_dispatcher import AgentDispatcher
from core.agent_registry import AgentRegistry
from core.planner import AraniPlanner, ordered_checks
from core.task_delegator import TaskDelegator
from core.verified_tasks import VerifiedTask


def test_unfamiliar_handoff_stops_on_unverified_analysis():
    request = "Inspect the kiln log, then calculate heat loss, then verify the estimate"
    plan = AraniPlanner().create_plan(request)
    assert [s.depends_on for s in plan.steps] == [[], [1], [2]]
    calls = []
    def worker(task, context):
        calls.append(context["action"])
        return {"status": "completed", "verified": len(calls) == 1}
    registry = AgentRegistry()
    for name, capability in [("DeveloperAgent", "development"), ("DataAgent", "data_analysis"),
                             ("VerifierAgent", "verification")]:
        registry.register(name, name, [capability], worker)
    assignments = TaskDelegator(registry).delegate(plan).assignments
    result = AgentDispatcher(registry).dispatch_dag(assignments)
    assert calls == ["inspect", "analyze_data"]
    assert [r.status for r in result.records] == ["completed", "failed", "failed"]


def test_checks_preserve_conditions_and_case():
    assert ordered_checks("Read logs then if ready verify totals") is None
    assert ordered_checks("Read logs then delete them") is None
    planner = AraniPlanner()
    for filename in ("Case.csv", "case.csv"):
        assert filename in planner.create_plan(f"Analyze {filename}").goal


def test_request_examples_remove_redundant_generation():
    from types import SimpleNamespace
    prompts = []
    class Model:
        def chat(self, **kwargs):
            prompts.append(kwargs["system_prompt"])
            return "def twice(x): return x*2"
    runtime = SimpleNamespace(llm=Model())
    worker = VerifiedTask(runtime, {}, "")
    writes = []
    def call(name, **args):
        if name == "write_file":
            writes.append(args["content"])
        return "PYTEST STATUS: PASSED"
    worker.call = call
    worker.code("Test x=4 (should return 8)", "twice")
    assert len(prompts) == 1 and "Arani supplies the tests" in prompts[0]
    assert "assert twice(4) == 8" in writes[1]


def test_mixed_probes_resume_without_replay(tmp_path):
    import pytest
    from tests.acceptance.local_soak import probe, run
    class Local:
        model_id = "test"
        calls = 0
        def generate(self, prompt, **kwargs):
            expected = probe(self.calls)
            self.calls += 1
            assert prompt == expected[1]
            return expected[2]

    model = Local()
    target = tmp_path / "soak.json"
    assert len({probe(i)[2] for i in range(1, 25, 5)}) == 5
    run(model, 3, target, mixed=True)
    report = run(model, 8, target, mixed=True, resume=True)
    assert report["exact"] == model.calls == 8
    with pytest.raises(ValueError):
        run(model, 10, target, resume=True)


def test_real_workbook_team(tmp_path):
    from core.frontdoor import handle_message
    from core.gateway import AraniGatewayHub
    from tools.asset_builders import WorkspaceAssetBuilders
    from tools.filesystem import AraniFilesystem
    from tools.data_analysis import WorkspaceDataTools
    fs = AraniFilesystem(str(tmp_path))
    WorkspaceAssetBuilders(fs).create_xlsx_workbook("Kiln.xlsx", [
        {"name": "Batch", "rows": [["Kilograms"], [15], [45], [30]]}])
    approvals = []
    def approve(event, details):
        approvals.append(details.get("tool"))
        return True
    hub = AraniGatewayHub(arani_root=tmp_path, config={
        "workspace": {"root": str(tmp_path)}, "agent": {"runtime": "pi"},
        "harness_learning": {"llm_reflection": False}}, approval_callback=approve)
    response = handle_message("Analyze Kiln.xlsx and create a report and slides", "cli", "local", hub=hub)
    assert response["status"] == "completed", str(response)[:2200]
    assert "Kiln_summary.docx" in response["answer"] and "Kiln_summary.pptx" in response["answer"]
    reader = WorkspaceDataTools(fs)
    assert "Kilograms averaged 30" in reader.extract_docx_text("Kiln_summary.docx")["text"]
    assert reader.extract_pptx_text("Kiln_summary.pptx")["slide_count"] == 2
    assert "create_docx_document" in approvals and "create_pptx_presentation" in approvals


def test_workbook_delivery_respects_denial_and_existing_files(tmp_path):
    from core.gateway import AraniGatewayHub
    from core.frontdoor import handle_message
    for case in ("deny", "existing", "malformed"):
        folder = tmp_path / case
        folder.mkdir()
        (folder / "sales.csv").write_text("Units\n5\n10\n" if case != "malformed" else "Units\n5,10\n")
        path = folder / "sales_summary.docx"
        if case == "existing":
            path.write_bytes(b"original")
        hub = AraniGatewayHub(arani_root=folder, config={
            "workspace": {"root": str(folder)}, "agent": {"runtime": "pi"},
            "harness_learning": {"llm_reflection": False}},
            approval_callback=lambda *args: case != "deny")
        result = handle_message("Analyze sales.csv and create a report", "cli", "local", hub=hub)
        assert result["status"] != "completed"
        if case == "existing":
            assert path.read_bytes() == b"original"
        else:
            assert not path.exists()


def test_lessons_follow_rank_and_prompt_budget(tmp_path):
    from core.harness_learning import ExperienceLibrary
    library = ExperienceLibrary(tmp_path)
    for cue in ("chart", "python", "download"):
        library.record_experience("coding", cue, cue=cue, lesson="Check the result carefully.",
                                  evidence="The last result was incorrect.")
    selected = []
    guidance = library.retrieve_guidance(domain="coding", query="python", selected=selected, max_chars=100)
    assert selected[0][:2] == ("coding", "python")
    assert selected[0][2] <= len(guidance) < selected[1][2]


def test_cross_check_sequence_and_nested_verification():
    from core.verification import result_problem
    plan = ordered_checks("Inspect measurements, next calculate averages, finally cross-check totals")
    assert [s.depends_on for s in plan.steps] == [[], [1], [2]]
    assert len({s.acceptance_criteria[0] for s in plan.steps}) == 3
    assert result_problem({"status": "completed", "summary": {"total_steps": 3, "completed_steps": 2}})
    check = {"status": "failed"}
    report = {"execution": [{"output": {"verification": {"checks": [check]}}}]}
    assert result_problem(report)
    check["status"] = "passed"
    assert result_problem(report) is None


def test_conflict_requires_matching_period_and_unit():
    from core.verified_tasks import conflicting_sources
    fact = "The recycling rate was 20% in 2025."
    assert conflicting_sources([fact, fact.replace("20%", "30%")]) == (1, 2)
    assert not conflicting_sources([fact, "The recycling rate was 30% in 2024."])
    assert not conflicting_sources([fact, "The recycling rate was 30 tonnes in 2025."])


def test_refusal_never_retried_or_delegated():
    registry = AgentRegistry()
    calls = []
    def denied(task, context):
        calls.append(task)
        raise PermissionError("denied")
    registry.register("DeveloperAgent", "dev", ["development"], denied)
    plan = ordered_checks("Inspect measurements then read totals")
    assignments = TaskDelegator(registry).delegate(plan).assignments
    result = AgentDispatcher(registry).dispatch_dag(assignments)
    assert len(calls) == 1
    assert not result.is_successful


def test_low_ram_bounds_workers_and_defers_low_risk_escalation(monkeypatch):
    from core.model_router import ModelRouter, RequestType
    monkeypatch.setattr("core.budget.free_memory_gib", lambda: 0.5)
    assert AgentDispatcher._worker_limit(4) == 1
    router = ModelRouter({"model": {"chat_model": "small", "task_model": "big",
                                    "model_switching": {"enabled": True}, "routing": {"adaptive_enabled": True}}})
    for _ in range(2):
        router.record_task_outcome("Translate hello", "small", "failed")
    assert router.select_model(RequestType.TASK, "Translate hello") == "small"
    monkeypatch.setattr("core.budget.free_memory_gib", lambda: 4)
    assert router.select_model(RequestType.TASK, "Translate hello") == "big"


def test_outbound_mail_settings_do_not_grant_read_access(monkeypatch):
    from core.frontdoor import handle_message
    monkeypatch.setenv("ARANI_SMTP_HOST", "mail.example.org")
    monkeypatch.delenv("ARANI_IMAP_HOST", raising=False)
    monkeypatch.delenv("ARANI_GMAIL_ACCESS_TOKEN", raising=False)
    query = "Do you have access to my mail"
    assert "not configured" in handle_message(query)["answer"]
    monkeypatch.setenv("ARANI_GMAIL_ACCESS_TOKEN", "synthetic")
    assert "haven't verified" in handle_message(query)["answer"]


def test_safe_pytest_flag_does_not_exempt_credentials(tmp_path):
    from memory.manager import MemoryManager
    manager = MemoryManager(tmp_path / "memory" / "test.db")
    manager.remember("Run pytest --tb=short with code=privatevalue", category="workflow")
    assert not manager.consolidate_dreams()["consolidated"]
