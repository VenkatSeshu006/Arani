"""Tests for core.verification.result_check and Pi finish-gate wiring (Phase 3)."""

from __future__ import annotations

import json
from types import SimpleNamespace

from core.pi_runtime import PiAgentRuntime
from core.verification import FactLedger, check_result
from tools.registry import ToolRegistry


def _setup_ledger(tmp_path):
    case_dir = tmp_path / "case"
    case_dir.mkdir(exist_ok=True)
    (case_dir / "doc.txt").write_text("Delivery deadline is June 15, 2026.\nPayment terms are Net 30.\n", encoding="utf-8")
    (case_dir / "conf.txt").write_text("Internal margin is 42 percent.\n", encoding="utf-8")
    ledger = FactLedger("t-res", case_dir, confidential_docs=["conf.txt"])
    f1, _ = ledger.record_fact("doc.txt", None, "Delivery deadline is June 15, 2026.")
    f2, _ = ledger.record_fact("conf.txt", None, "Internal margin is 42 percent.")
    return case_dir, ledger, f1, f2


def test_result_check_rules_cover_every_failure_and_valid_pass(tmp_path):
    _, ledger, f1, f2 = _setup_ledger(tmp_path)

    # 1. Uncited claim
    r1 = check_result(ledger, "Summary", [{"text": "Some claim", "fact_ids": []}])
    assert not r1.ok and any(p.code == "uncited_claim" for p in r1.problems)

    # 2. Unknown fact_id
    r2 = check_result(ledger, "Summary", [{"text": "Some claim", "fact_ids": ["F99"]}])
    assert not r2.ok and any(p.code == "unknown_fact_id" for p in r2.problems)

    # 3. Confidential fact
    r3 = check_result(ledger, "Summary", [{"text": "Margin", "fact_ids": [f2.fact_id]}])
    assert not r3.ok and any(p.code == "confidential_fact" for p in r3.problems)

    # 4. Open questions
    r4 = check_result(ledger, "Summary", [{"text": "Deadline", "fact_ids": [f1.fact_id]}], open_questions=["Need amendment?"])
    assert not r4.ok and any(p.code == "open_questions" for p in r4.problems)

    # 5. Missing required item (never leaks item name in message)
    r5 = check_result(
        ledger, "Summary", [{"text": "Deadline", "fact_ids": [f1.fact_id], "item": "deadline"}],
        required_items=["deadline", "secret_hidden_clause"],
    )
    assert not r5.ok and any(p.code == "missing_required_item" for p in r5.problems)
    assert all("secret_hidden_clause" not in p.message for p in r5.problems)

    # 6. Bounds
    r6 = check_result(ledger, "x" * 4001, [{"text": "Deadline", "fact_ids": [f1.fact_id]}])
    assert not r6.ok and any(p.code == "summary_too_long" for p in r6.problems)

    # 7. TaskCritic failure propagated
    bad_plan = SimpleNamespace(steps=[SimpleNamespace(step_number=1, action="research", description="Read", expected_outputs=[], acceptance_criteria=[], depends_on=[])])
    r7 = check_result(
        ledger, "Summary", [{"text": "Deadline", "fact_ids": [f1.fact_id]}],
        plan=bad_plan, execution_report={"status": "completed", "execution": [], "verification": {"records": []}},
    )
    assert not r7.ok and any(p.code == "orchestrator_critic_failed" for p in r7.problems)

    # Complete valid result passes
    ok = check_result(
        ledger, "All clear",
        [
            {"text": "Deadline is June 15.", "fact_ids": [f1.fact_id], "item": "deadline"},
            {"text": "Unsigned addendum", "fact_ids": [], "escalate": True, "reason": "Addendum missing", "item": "addendum"},
        ],
        required_items=["deadline", "addendum"],
    )
    assert ok.ok and ok.problems == []


def test_three_refusals_escalate_and_flag_off_is_unchanged(tmp_path):
    case_dir, _, _, _ = _setup_ledger(tmp_path)
    calls = {"n": 0}

    class _BadSubmitLLM:
        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            calls["n"] += 1
            return json.dumps({
                "action": "submit_result",
                "arguments": {"summary": "Bad", "claims": [{"text": "Unsupported", "fact_ids": []}]},
            })

    rt = PiAgentRuntime(
        llm=_BadSubmitLLM(),
        config={"verified_work": {"enabled": True, "max_refusals": 3, "require_signoff": True}},
        arani_root=tmp_path,
        registry=ToolRegistry(),
        max_steps=10,
    )
    res = rt.run("Review contract", context={"task_id": "esc-1", "verified_work": {"case_dir": str(case_dir), "ledger_db": str(tmp_path / "vw.db")}})
    assert res["status"] == "escalated"
    assert calls["n"] == 3  # no extra model calls after limit

    # Flag OFF: plain text finishes immediately as completed (unchanged behavior)
    class _PlainLLM:
        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            assert all(t["name"] != "submit_result" for t in (tools or []))
            return "All good."

    rt_off = PiAgentRuntime(llm=_PlainLLM(), config={"verified_work": {"enabled": False}}, arani_root=tmp_path, registry=ToolRegistry())
    res_off = rt_off.run("Review contract")
    assert res_off["status"] == "completed"
    assert res_off["answer"] == "All good."
