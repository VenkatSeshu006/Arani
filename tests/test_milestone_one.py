from core.agent_dispatcher import AgentDispatcher
from core.agent_registry import AgentRegistry
from core.harness_learning import ExperienceLibrary, propose_probe_compose
from core.planner import ordered_checks
from core.task_delegator import TaskDelegator
from core.verification import result_problem


def test_independent_inputs_join_and_block_downstream(tmp_path):
    plan = ordered_checks("First inspect kiln A and independently inspect kiln B, then calculate yield, finally verify totals")
    assert [s.depends_on for s in plan.steps] == [[], [], [1, 2], [3]]
    def execute(task, context):
        return {"status": "completed", "result": {"verified": "kiln B" not in task}}
    registry = AgentRegistry()
    for name, cap in [("DeveloperAgent", "development"), ("DataAgent", "data_analysis"),
                      ("VerifierAgent", "verification")]:
        registry.register(name, name, [cap], execute)
    assignments = TaskDelegator(registry).delegate(plan).assignments
    for parallel in (False, True):
        result = AgentDispatcher(registry).dispatch(assignments, parallel=parallel)
        assert sorted(r.step_number for r in result.failed) == [2, 3, 4]


def test_contradictory_probe_is_not_adopted(tmp_path):
    lib = ExperienceLibrary(tmp_path)
    result = propose_probe_compose("inspect totals", lambda *_: {
        "status": "completed", "result": {"verification": {"passed": False}}},
        library=lib, k=1)
    assert result["probes"][0]["status"] == "needs_review"
    assert not lib.list_entries()
    assert result_problem({"result": {"execution": [{"output": {"verified": False}}]}})


def test_repeated_lesson_retains_history_until_content_changes(tmp_path):
    lib = ExperienceLibrary(tmp_path)
    def record(lesson):
        lib.record_experience("coding", "draft", cue="python draft", lesson=lesson, evidence="verified tests")
    record("Check boundaries before running tests.")
    lib.evaluate_lesson("coding", "draft", True)
    record("Check boundaries before running tests.")
    assert ExperienceLibrary(tmp_path).list_entries()[0]["wins"] == "1"
    record("Check the input type before running tests.")
    assert ExperienceLibrary(tmp_path).list_entries()[0]["wins"] == "0"


def test_chat_template_lookup_never_loads_embeddings(tmp_path, monkeypatch):
    from core.frontdoor import build_conversational_system_prompt
    from memory.knowledge import KnowledgeStore
    calls = []
    monkeypatch.setattr(KnowledgeStore, "_embeddings", lambda self, texts: calls.append(texts) or [])
    build_conversational_system_prompt(tmp_path, {"model": {"embedding_model": "local"}}, "Explain gravity")
    assert not calls


def test_polite_variants_share_feedback_without_downrouting_actions(monkeypatch):
    from core.model_router import ModelRouter, RequestType
    monkeypatch.setattr("core.budget.free_memory_gib", lambda: 4)
    router = ModelRouter({"model": {"chat_model": "small", "task_model": "big",
                                    "model_switching": {"enabled": True}, "routing": {"adaptive_enabled": True}}})
    assert router.select_model(RequestType.TASK, "Could you please summarise this sentence?") == "small"
    for _ in range(2):
        router.record_task_outcome("Please summarise these words", "small", "failed")
    assert router.select_model(RequestType.TASK, "Summarize the following") == "big"
    assert not router.classify_task_complexity("Please rewrite this and submit it")["low_risk"]


def test_slide_lesson_survives_reopen_and_fits_worker_budget(tmp_path):
    from types import SimpleNamespace
    from core.harness_learning import ExperienceReflector
    from core.verified_tasks import VerifiedTask

    ExperienceReflector(ExperienceLibrary(tmp_path)).reflect_and_record(
        "Draft a presentation about pottery safety.",
        {"agent": "PiAgentRuntime", "status": "incomplete",
         "tool_calls": [{"tool": "slide_plan", "status": "failed"}]},
    )
    hint = ExperienceLibrary(tmp_path).retrieve_guidance(
        domain="writing", query="Draft a presentation about agriculture.", limit=1)
    assert 0 < len(hint) <= 220
    llm = SimpleNamespace(chat=lambda **kw: kw["messages"][0]["content"])
    worker = VerifiedTask(SimpleNamespace(llm=llm), {}, hint)
    task = "Create slides. Use exactly two | separators per content line."
    assert "Replace the example content" in worker.generate("", task)
    assert worker.generate("", "Return slides as JSON") == "Return slides as JSON"
    assert VerifiedTask(worker.runtime, {}).generate("", task) == task


def test_nested_paused_work_cannot_be_delivered():
    for status in ("paused", "planning_failed"):
        assert result_problem({"status": "completed", "result": {"status": status}})
