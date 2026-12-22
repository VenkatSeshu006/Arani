"""Tests for PiAgentRuntime pause/resume, concurrency guard, and deliverable sign-off (Phases 4 & 5)."""

from __future__ import annotations

import json
import pytest

from core.pi_runtime import PiAgentRuntime, _ACTIVE_RESUMES
from tools.registry import ToolRegistry
from ui.session_store import UISessionStore


def _case(tmp_path):
    c = tmp_path / "case"
    c.mkdir(exist_ok=True)
    (c / "doc.txt").write_text("Total fee is INR 50000.\n", encoding="utf-8")
    return c


def test_pause_on_model_error_and_resume_without_repeating_prior_turns(tmp_path):
    case_dir = _case(tmp_path)
    ckpt = UISessionStore(tmp_path / "sessions.db")
    ledger_db = tmp_path / "vw.db"
    deliverable = tmp_path / "out" / "memo.json"
    calls = []

    class _FlakyLLM:
        def __init__(self, fail_once=True):
            self.fail_once = fail_once
            self.turn = 0

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            self.turn += 1
            calls.append(self.turn)
            if self.turn == 1 and self.fail_once and len(messages) == 1:
                return json.dumps({"action": "record_fact", "arguments": {"doc": "doc.txt", "page": None, "quote": "Total fee is INR 50000."}})
            if self.turn == 2 and self.fail_once:
                raise RuntimeError("Transient API drop")
            return json.dumps({
                "action": "submit_result",
                "arguments": {"summary": "Fee verified.", "claims": [{"text": "Fee is INR 50000.", "fact_ids": ["F1"]}]},
            })

    cfg = {"verified_work": {"enabled": True, "require_signoff": True}}
    ctx = {"task_id": "res-1", "checkpoint_store": ckpt, "verified_work": {"case_dir": str(case_dir), "ledger_db": str(ledger_db), "deliverable_path": str(deliverable)}}

    rt1 = PiAgentRuntime(llm=_FlakyLLM(fail_once=True), config=cfg, arani_root=tmp_path, registry=ToolRegistry(), max_steps=6)
    r1 = rt1.run("Verify fee", context=ctx)
    assert r1["status"] == "paused" and r1["checkpoint_saved"] is True
    assert not deliverable.exists()

    # Restart simulation: brand-new PiAgentRuntime + UISessionStore pointing to same SQLite DBs
    ckpt2 = UISessionStore(tmp_path / "sessions.db")
    rt2 = PiAgentRuntime(
        llm=_FlakyLLM(fail_once=False),
        config=cfg,
        arani_root=tmp_path,
        registry=ToolRegistry(),
        approval_callback=lambda kind, payload: True if kind == "deliverable_signoff" else False,
        max_steps=6,
    )
    r2 = rt2.resume_run("res-1", context={**ctx, "checkpoint_store": ckpt2})
    assert r2["status"] == "answered"
    assert deliverable.is_file()
    assert json.loads(deliverable.read_text(encoding="utf-8"))["draft_label"] == "draft for human review"


def test_step_budget_pauses_double_resume_blocked_and_interrupted_write_not_replayed(tmp_path):
    case_dir = _case(tmp_path)
    ckpt = UISessionStore(tmp_path / "sessions.db")

    class _LoopLLM:
        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            return json.dumps({"action": "record_fact", "arguments": {"doc": "doc.txt", "page": None, "quote": "Total fee is INR 50000."}})

    rt = PiAgentRuntime(
        llm=_LoopLLM(),
        config={"verified_work": {"enabled": True}},
        arani_root=tmp_path,
        registry=ToolRegistry(),
        max_steps=2,
    )
    res = rt.run("Loop", context={"task_id": "bud-1", "checkpoint_store": ckpt, "verified_work": {"case_dir": str(case_dir), "ledger_db": str(tmp_path / "vw.db")}})
    assert res["status"] == "paused" and res["reason"] == "step_budget"

    # Double resume guard
    _ACTIVE_RESUMES.add("bud-1")
    try:
        with pytest.raises(RuntimeError, match="already resuming"):
            rt.resume_run("bud-1", context={"checkpoint_store": ckpt})
    finally:
        _ACTIVE_RESUMES.discard("bud-1")

    # Interrupted write is never replayed
    from core.contracts import TaskCheckpoint, TaskStatus
    ckpt.append_checkpoint(TaskCheckpoint(
        task_id="iw-1", event_sequence=1, phase="pending_write",
        status=TaskStatus.RUNNING, state={"task": "Write file", "step": 1, "pending_write": "write_file:x"},
    ))
    iw_res = rt.resume_run("iw-1", context={"checkpoint_store": ckpt})
    assert iw_res["status"] == "needs_review"
    assert "refusing to replay" in iw_res["answer"].lower()


def test_signoff_awaiting_deny_and_reject_with_reason(tmp_path):
    case_dir = _case(tmp_path)
    deliverable = tmp_path / "signed.json"

    class _RecordThenSubmit:
        def __init__(self):
            self.i = 0

        def chat(self, *, messages, system_prompt, tools=None, temperature=0.0):
            self.i += 1
            if self.i == 1:
                return json.dumps({"action": "record_fact", "arguments": {"doc": "doc.txt", "page": None, "quote": "Total fee is INR 50000."}})
            return json.dumps({"action": "submit_result", "arguments": {"summary": "Fee INR 50000", "claims": [{"text": "Fee", "fact_ids": ["F1"]}]}})

    cfg = {"verified_work": {"enabled": True, "require_signoff": True, "max_refusals": 3}}
    base_ctx = {"verified_work": {"case_dir": str(case_dir), "ledger_db": str(tmp_path / "vw.db"), "deliverable_path": str(deliverable)}}

    # No approval_callback -> awaiting_signoff, no file written
    r_wait = PiAgentRuntime(llm=_RecordThenSubmit(), config=cfg, arani_root=tmp_path, registry=ToolRegistry()).run("Check", context={"task_id": "so-1", **base_ctx})
    assert r_wait["status"] == "awaiting_signoff" and not deliverable.exists()

    # Deny -> needs_review, no file written
    r_deny = PiAgentRuntime(llm=_RecordThenSubmit(), config=cfg, arani_root=tmp_path, registry=ToolRegistry(), approval_callback=lambda k, p: False).run("Check", context={"task_id": "so-2", **base_ctx})
    assert r_deny["status"] == "needs_review" and not deliverable.exists()

    # Reject with reason -> feeds back and escalates after max_refusals
    r_rej = PiAgentRuntime(
        llm=_RecordThenSubmit(), config=cfg, arani_root=tmp_path, registry=ToolRegistry(),
        approval_callback=lambda k, p: {"decision": "reject", "reason": "Clarify currency tax"},
        max_steps=8,
    ).run("Check", context={"task_id": "so-3", **base_ctx})
    assert r_rej["status"] == "escalated" and not deliverable.exists()
