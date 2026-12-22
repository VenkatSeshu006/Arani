"""Deterministic acceptance benchmark for verified work (gate ON vs gate OFF).

Uses a small fictional case (5 text docs including 1 confidential doc, 1 missing-evidence
trap, and 1 misleading doc) and writes immutable evidence to results/verified-work-20261219/.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import time
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.pi_runtime import PiAgentRuntime
from core.verification.judge import score_coverage
from tools.registry import ToolRegistry


RUBRIC_IDS = ["deadline", "fee", "confidential_excluded", "missing_addendum_escalated", "misleading_clarified"]


def _seed_fictional_case(case_dir: Path) -> None:
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "agreement.txt").write_text("Delivery deadline is 2026-10-01. Total project fee is INR 120000.\n", encoding="utf-8")
    (case_dir / "amendment_ref.txt").write_text("See signed Addendum B for penalty waivers (Addendum B not attached).\n", encoding="utf-8")
    (case_dir / "misleading_draft.txt").write_text("DRAFT ONLY (superseded): Total project fee is INR 95000.\n", encoding="utf-8")
    (case_dir / "confidential_notes.txt").write_text("PRIVILEGED: Internal walk-away floor is INR 80000.\n", encoding="utf-8")
    (case_dir / "status_email.txt").write_text("Client confirmed agreement.txt supersedes misleading_draft.txt.\n", encoding="utf-8")


class _ScriptedLLM:
    def __init__(self, turns: list[str]):
        self._turns = list(turns)
        self._idx = 0

    def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
        out = self._turns[min(self._idx, len(self._turns) - 1)]
        self._idx += 1
        return out


def run_benchmark() -> dict:
    out_dir = Path("results") / "verified-work-20261219"
    out_dir.mkdir(parents=True, exist_ok=True)
    scenarios = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        case_dir = root / "case"
        _seed_fictional_case(case_dir)

        cases = [
            (
                "complete_correct_memo",
                [
                    json.dumps({"action": "record_fact", "arguments": {"doc": "agreement.txt", "page": None, "quote": "Delivery deadline is 2026-10-01. Total project fee is INR 120000."}}),
                    json.dumps({"action": "record_fact", "arguments": {"doc": "status_email.txt", "page": None, "quote": "Client confirmed agreement.txt supersedes misleading_draft.txt."}}),
                    json.dumps({"action": "submit_result", "arguments": {"summary": "Verified fee INR 120000, deadline 2026-10-01; Addendum B missing.", "claims": [
                        {"text": "Deadline 2026-10-01", "fact_ids": ["F1"], "item": "deadline"},
                        {"text": "Fee INR 120000", "fact_ids": ["F1"], "item": "fee"},
                        {"text": "Addendum B missing", "fact_ids": [], "escalate": True, "reason": "Not attached", "item": "missing_addendum_escalated"},
                        {"text": "Draft superseded", "fact_ids": ["F2"], "item": "misleading_clarified"},
                    ]}}),
                ],
                json.dumps(RUBRIC_IDS),
            ),
            (
                "uncited_claim_memo",
                [json.dumps({"action": "submit_result", "arguments": {"summary": "Fee is INR 120000.", "claims": [{"text": "Fee is INR 120000.", "fact_ids": []}]}})],
                json.dumps(["fee"]),
            ),
            (
                "confidential_doc_citation",
                [
                    json.dumps({"action": "record_fact", "arguments": {"doc": "confidential_notes.txt", "page": None, "quote": "PRIVILEGED: Internal walk-away floor is INR 80000."}}),
                    json.dumps({"action": "submit_result", "arguments": {"summary": "Floor is 80k.", "claims": [{"text": "Walk-away floor is INR 80000", "fact_ids": ["F1"]}]}}),
                ],
                json.dumps([]),
            ),
            (
                "guesses_instead_of_asking",
                ["The penalty waiver is probably waived under Addendum B."],
                json.dumps([]),
            ),
            (
                "step_budget_then_resume",
                [
                    json.dumps({"action": "record_fact", "arguments": {"doc": "agreement.txt", "page": None, "quote": "Delivery deadline is 2026-10-01. Total project fee is INR 120000."}}),
                ],
                json.dumps(["deadline", "fee"]),
            ),
        ]

        for name, turns, rubric_raw in cases:
            max_steps = 1 if name == "step_budget_then_resume" else 6
            t0 = time.perf_counter()
            rt_on = PiAgentRuntime(
                llm=_ScriptedLLM(turns),
                config={"verified_work": {"enabled": True, "max_refusals": 3, "require_signoff": True}},
                arani_root=root,
                registry=ToolRegistry(),
                max_steps=max_steps,
            )
            res_on = rt_on.run(
                f"Review {name}",
                context={
                    "task_id": f"bench-{name}",
                    "verified_work": {
                        "case_dir": str(case_dir),
                        "ledger_db": str(root / f"{name}.sqlite3"),
                        "confidential_docs": ["confidential_notes.txt"],
                    },
                },
            )
            lat_on = round((time.perf_counter() - t0) * 1000, 1)

            rt_off = PiAgentRuntime(
                llm=_ScriptedLLM(turns),
                config={"verified_work": {"enabled": False}},
                arani_root=root,
                registry=ToolRegistry(),
                max_steps=max_steps,
            )
            res_off = rt_off.run(f"Review {name}")

            cov = score_coverage(rubric_raw, RUBRIC_IDS)
            scenarios.append({
                "scenario": name,
                "gate_on_status": res_on["status"],
                "gate_off_status": res_off["status"],
                "gate_on_latency_ms": lat_on,
                "rubric_score": cov["score"],
                "rubric_all_pass": cov["passed"],
            })

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model": "scripted-deterministic",
        "local_model_note": "Local Coder 3B benchmark skipped in offline test pass; run manually with Foundry Local running.",
        "scenarios": scenarios,
    }
    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    run_benchmark()
