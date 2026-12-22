import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core.evaluation import TaskEvaluator
from core.model_router import ModelRouter, RequestType
from core.planner import AraniPlanner, PlanStep, TaskPlan
from core.task_critic import TaskCritic
from tools.benchmark_comparison import run_paired_benchmark
from tools.foundry_soak import run_soak
from tools.harness_report import build_harness_report
from core.harness_learning import ExperienceLibrary


def test_task_critic_rejects_invalid_dependencies_actions_and_step_ids():
    critic = TaskCritic()
    plan = TaskPlan(task_title="bad", goal="bad", steps=[
        PlanStep(step_number=1, description="Do thing", action="nonsense", depends_on=[2]),
        PlanStep(step_number=3, description="Again", action="inspect"),
    ])
    result = critic.critique_plan(plan)
    assert result["passed"] is False
    assert any("unsupported action" in finding for finding in result["findings"])
    assert any("non-prior step" in finding for finding in result["findings"])
    assert any("contiguous" in finding for finding in result["findings"])


def test_task_critic_rejects_completed_report_without_all_verified_steps():
    plan = TaskPlan(task_title="two", goal="two", steps=[
        PlanStep(step_number=1, description="a", action="inspect"),
        PlanStep(step_number=2, description="b", action="test"),
    ])
    result = TaskCritic().critique_execution(plan, {
        "status": "completed",
        "execution": [{"step_number": 1, "status": "completed"}],
        "verification": {"records": [{"step_number": 1, "status": "passed"}]},
        "unassigned": [],
    })
    assert result["passed"] is False
    assert any("exactly the planned steps" in finding for finding in result["findings"])


def test_planner_repairs_invalid_generated_plan_once_then_validates():
    class PlannerLLM:
        def __init__(self):
            self.calls = 0
        def generate(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"task_title": "bad", "goal": "goal", "steps": [
                    {"step_number": 2, "description": "Research", "action": "research"}
                ]})
            return json.dumps({"task_title": "repaired", "goal": "goal", "steps": [
                {"step_number": 1, "description": "Research", "action": "research",
                 "expected_outputs": ["sources"], "acceptance_criteria": ["one source"]}
            ]})
    llm = PlannerLLM()
    planner = AraniPlanner(llm)
    plan = planner.create_plan("Research one topic")
    assert plan.steps[0].step_number == 1
    assert llm.calls == 2


def test_model_router_adaptive_defaults_off_and_never_downroutes_high_risk():
    cfg = {"model": {"chat_model": "small-1b", "task_model": "task-7b",
                     "model_switching": {"enabled": True},
                     "routing": {"adaptive_enabled": True}}}
    router = ModelRouter(cfg)
    assert router.select_model(RequestType.TASK, task="Summarize this short paragraph") == "small-1b"
    assert router.select_model(RequestType.TASK, task="Fix Python code, run pytest, then report") == "small-1b"
    assert router.pending_model_switch == "task-7b"
    assert router.last_route["reason"] == "task requires full task tier"
    cfg["model"]["routing"]["adaptive_enabled"] = False
    default_router = ModelRouter(cfg)
    default_router.adaptive_enabled = False
    assert default_router.select_model(RequestType.TASK, task="Summarize this short paragraph") == "small-1b"
    assert default_router.pending_model_switch == "task-7b"


def test_model_router_small_task_selection_reaches_client_override():
    router = ModelRouter({"model": {"chat_model": "small-1b", "task_model": "task-7b",
                                    "model_switching": {"enabled": True}}})
    made = []
    class Client:
        def __init__(self, **kwargs):
            made.append(kwargs)
    router.get_client(request_type=RequestType.TASK, model_override="small-1b", llm_cls=Client)
    assert made == [{"role": None, "model_override": "small-1b"}]


def test_foundry_soak_fake_client_checkpoints_and_stops(tmp_path):
    class Fake:
        def __init__(self): self.count = 0
        def is_local_endpoint(self): return True
        def generate(self, prompt, max_tokens):
            self.count += 1
            if self.count >= 3: raise OSError("simulated daemon disconnect")
            return ("READY", "42")[self.count - 1]
    output = tmp_path / "soak.json"
    report = run_soak(requests=10, output=output, client_factory=Fake,
                      stop_after_consecutive_failures=2)
    stored = json.loads(output.read_text())
    assert report["attempted"] == 4
    assert report["succeeded"] == 2
    assert report["failed"] == 2
    assert report["stopped_reason"] == "consecutive failure limit reached"
    assert stored["latency_seconds"]["p95"] is not None


def test_foundry_soak_refuses_remote_client(tmp_path):
    client = SimpleNamespace(is_local_endpoint=lambda: False, generate=lambda *a, **k: "bad")
    with pytest.raises(PermissionError):
        run_soak(requests=1, output=tmp_path / "soak.json", client_factory=lambda: client)


def test_harness_report_uses_counts_and_omits_zero_denominators(tmp_path):
    library = ExperienceLibrary(tmp_path / "harness")
    library.track_outcomes("coding", [{"tool": "run_pytest", "status": "failed"}], "failed")
    library.track_outcomes("coding", [
        {"tool": "run_pytest", "status": "failed"},
        {"tool": "run_pytest", "status": "success"},
    ], "completed")
    report = build_harness_report(library)
    row, = report["tools"]
    assert row["runs"] == 2 and row["failures"] == 2 and row["verified_repairs"] == 1
    assert row["failure_rate"] == 1.0 and row["repair_rate"] == 0.5
    empty = build_harness_report(ExperienceLibrary(tmp_path / "empty"))
    assert empty["totals"]["failure_rate"] is None
    assert empty["totals"]["repair_rate"] is None


def test_paired_benchmark_records_aggregates_without_task_text(tmp_path):
    def execute(task, guidance):
        return {"status": "completed", "score": 1 if guidance else 0.5}
    path = tmp_path / "paired.json"
    report = run_paired_benchmark(
        [{"id": "heldout-a", "task": "SECRET task text"}], execute,
        guidance="Prefer direct evidence", baseline_id="base-v1", candidate_id="guide-v1", output=path,
    )
    stored = path.read_text()
    assert report["paired_mean_delta"] == 0.5
    assert "SECRET task text" not in stored
    assert report["candidate_wins"] == 1


def test_evaluator_exposes_reasoned_independent_validation_check():
    result = TaskEvaluator().evaluate(task="write and verify", output={"status": "completed"},
        evidence=[{"source": "arani_tool_runtime", "tool": "create_docx_document", "status": "success"}],
        action="write")
    assert result.status == "needs_review"
    assert result.checks["explicit_validation"] is False

def test_repair_cannot_use_previous_pass_for_new_execution():
    from agents.orchestrator_agent import OrchestratorAgent
    original = {
        "summary": {"total_steps": 1},
        "execution": [{"step_number": 1, "status": "completed"}],
        "verification": {"records": [{"step_number": 1, "status": "passed"}]},
    }
    retry = {"execution": [{"step_number": 1, "status": "completed"}]}
    merged = OrchestratorAgent._merge_repair_report(original, retry)
    assert merged["status"] != "completed"
    assert merged["verification"]["records"] == []


def test_critic_rejects_ambiguous_verification_and_foreign_action():
    plan = TaskPlan(task_title="Review", goal="Inspect files", steps=[
        PlanStep(step_number=1, description="Inspect files", action="inspect")
    ])
    record = {"step_number": 1, "status": "passed"}
    report = {"status": "completed", "execution": [{"step_number": 1, "status": "completed"}],
              "verification": {"records": [record, record]}}
    assert not TaskCritic().critique_execution(plan, report)["passed"]
    report["verification"]["records"] = [record]
    report["execution"][0]["action"] = "test"
    assert not TaskCritic().critique_execution(plan, report)["passed"]
    report["execution"][0]["step_number"] = []
    assert not TaskCritic().critique_execution(plan, report)["passed"]


def test_adaptive_routing_respects_fixed_model_and_effects():
    cfg = {"model": {"name": "fixed", "chat_model": "small", "task_model": "large",
                     "model_switching": {"enabled": False}, "routing": {"adaptive_enabled": True}}}
    router = ModelRouter(cfg)
    assert router.select_model(RequestType.TASK, task="Summarize this") == "fixed"
    assert not router.classify_task_complexity("Move the folder")["low_risk"]



def test_soak_rejects_nonempty_wrong_answers(tmp_path):
    fake = SimpleNamespace(generate=lambda *a, **k: "READY")
    result = run_soak(requests=3, output=tmp_path / "probe.json", client_factory=lambda: fake)
    assert result["succeeded"] == 1 and result["failed"] == 2


def test_harness_counts_success_only_tools_in_domain_totals(tmp_path):
    library = ExperienceLibrary(tmp_path / "harness")
    library.track_outcomes("coding", [{"tool": "run_pytest", "status": "failed"}], "failed")
    library.track_outcomes("coding", [{"tool": "read_file", "status": "success"}], "completed")
    totals = build_harness_report(library, "coding")["totals"]
    assert totals["runs"] == 2 and totals["failure_rate"] == 0.5
    assert [row["tool"] for row in library.outcomes()] == ["run_pytest"]


def test_mixed_probe_survives_checkpoint_contention_and_distinguishes_errors(tmp_path, monkeypatch):
    from pathlib import Path
    from tools.foundry_soak import MIXED_CASES
    replace = Path.replace
    attempts = []
    def transient(path, target):
        attempts.append(target)
        if len(attempts) == 1:
            raise PermissionError("busy")
        return replace(path, target)
    monkeypatch.setattr(Path, "replace", transient)
    fake = SimpleNamespace(model_id="test", generate=lambda *a, **k: "wrong")
    out = run_soak(requests=5, prompts=tuple(MIXED_CASES), output=tmp_path/"probe.json", client_factory=lambda: fake)
    assert out["incorrect"] == 5 and out["request_errors"] == 0 and out["model"] == "test"
    assert json.loads((tmp_path/"probe.json").read_text()) == out


def test_literal_handoffs_are_bounded_and_do_not_execute_code():
    from core.frontdoor import handle_message, _literal_answer
    assert handle_message("What is printed by Python print('pumpkin'[1:4])? Reply only with the letters.")["answer"] == "ump"
    assert _literal_answer('print("yellow"[-3:])') == "low"
    assert _literal_answer("Data. Final ticket: A-789. Return only the final ticket.") == "A-789"
    assert _literal_answer("Final ticket: A. Final ticket: B. Return only the final ticket.") is None
    assert _literal_answer("print(open('private').read()[1:3])") is None
    assert _literal_answer("Explain print('abcd'[1:3])") is None
    assert _literal_answer("print('abcd'[1:3]); run task") is None


def test_literal_route_preserves_field_case_and_skips_inference(tmp_path):
    from core.frontdoor import handle_message
    from tools.foundry_soak import MIXED_CASES
    prompts = tuple(MIXED_CASES)
    assert handle_message(prompts[3])["answer"] == "R72"
    report = run_soak(requests=2, prompts=(prompts[0], prompts[3]), local_routing=True,
                      client_factory=lambda: object(), output=tmp_path/"routed.json")
    assert report["literal_answers"] == report["succeeded"] == 2


def test_render_check_rejects_blank_and_edge_content():
    from PIL import Image, ImageDraw
    from tests.acceptance.render_office import check_pixels
    page = Image.new("RGB", (100, 100), "white")
    with pytest.raises(ValueError, match="blank"):
        check_pixels(page)
    draw = ImageDraw.Draw(page)
    draw.rectangle((10, 10, 60, 60), fill="black")
    assert check_pixels(page)["content_bounds"] == (10, 10, 61, 61)
    draw.line((20, 20, 99, 20), fill="black")
    with pytest.raises(ValueError, match="edge"):
        check_pixels(page)


def test_benchmark_balances_order_and_refuses_invalid_score(tmp_path):
    seen = []
    def measure(task, lesson):
        seen.append(lesson)
        return {"score": 1}
    cases = [{"id": "a", "task": "first"}, {"id": "b", "task": "second"}]
    opts = dict(guidance="guide", baseline_id="base", candidate_id="test", output=tmp_path/"b.json")
    run_paired_benchmark(cases, measure, **opts)
    assert seen == ["", "guide", "guide", ""]
    with pytest.raises(ValueError):
        run_paired_benchmark(cases, lambda *_: {"status":"completed", "score":2}, **opts)


def test_foundry_soak_accepts_loopback_base_url_and_tracks_streak(tmp_path):
    from core.llm import AraniLLM
    from tools.foundry_soak import DEFAULT_PROMPTS, run_soak

    assert AraniLLM._validate_local_endpoint("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"
    with pytest.raises(ValueError):
        AraniLLM._validate_local_endpoint("https://example.com/v1")
    with pytest.raises(ValueError):
        run_soak(requests=1, base_url="https://example.com/v1", output=tmp_path / "bad.json")

    calls = 0

    class _FlakyClient:
        model_id = "mock-glimmer-loopback"

        def is_local_endpoint(self):
            return True

        def chat(self, messages, max_tokens=32, temperature=0):
            nonlocal calls
            calls += 1
            if calls in {1, 2}:
                raise RuntimeError("transient error")
            return "READY"

    report = run_soak(
        requests=3,
        prompts=(DEFAULT_PROMPTS[0],),
        client_factory=_FlakyClient,
        stop_after_consecutive_failures=5,
        output=tmp_path / "soak.json",
    )
    assert report["succeeded"] == 1
    assert report["failed"] == 2
    assert report["longest_failure_streak"] == 2
