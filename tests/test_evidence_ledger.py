"""Focused tests for core.evidence_ledger, evidence_ledger tool, and evidence-audit skill."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.evidence_ledger import (
    EvidenceError,
    EvidenceLedger,
    FactLimitError,
    MAX_FACTS_PER_ITEM,
    quote_on_page,
    verify_checklist_coverage,
    verify_claims_against_quotes,
)


def _base_ledger(tmp_path: Path, run_id: str = "audit-1") -> EvidenceLedger:
    ledger = EvidenceLedger(tmp_path, run_id)
    ledger.set_checklist([
        {
            "id": "sla_terms",
            "question": "What uptime SLA applies?",
            "evidence_needed": "Signed SLA clause.",
            "needs_integrity_check": False,
        },
        {
            "id": "notice_sent",
            "question": "Was written notice properly signed and sent?",
            "evidence_needed": "Signed termination notice.",
            "needs_integrity_check": True,
        },
    ])
    return ledger


def test_quote_on_page_normalizes_typography_and_enforces_min_length():
    page = "Vendor guarantees\u00a0“99.9% uptime” \u2014 measured monthly."
    assert quote_on_page('guarantees "99.9% uptime" - measured', page) is True
    assert quote_on_page("99.9%", page) is False
    assert quote_on_page("99.5% uptime", page) is False


def test_document_registration_path_traversal_and_fact_limits(tmp_path):
    doc_file = tmp_path / "sla.md"
    doc_file.write_text("Section 4: Vendor guarantees 99.9% monthly uptime. Credit applies at 99.5%. Escalation takes 24 hours. Review occurs quarterly.", encoding="utf-8")

    ledger = _base_ledger(tmp_path)
    with pytest.raises(EvidenceError):
        EvidenceLedger(tmp_path, "../escape")
    with pytest.raises(EvidenceError):
        ledger.register_document("bad", path="../outside.md")

    meta = ledger.register_document("sla", path="sla.md")
    assert meta["page_count"] == 1

    # Altered quote rejected and logged.
    with pytest.raises(EvidenceError):
        ledger.record_fact("sla_terms", "sla", 1, "Vendor guarantees 99.99% uptime", "Wrong figure")
    assert len(ledger.data["rejected_facts"]) == 1

    quotes = [
        "Vendor guarantees 99.9% monthly uptime.",
        "Credit applies at 99.5%.",
        "Escalation takes 24 hours.",
    ]
    for idx, q in enumerate(quotes, start=1):
        res = ledger.record_fact("sla_terms", "sla", 1, q, f"Fact {idx}")
        assert res["id"] == f"F{idx}"

    # 4th fact hits MAX_FACTS_PER_ITEM without adding to rejected_facts.
    with pytest.raises(FactLimitError):
        ledger.record_fact("sla_terms", "sla", 1, "Review occurs quarterly.", "Extra fact")
    assert len(ledger.data["facts"]) == MAX_FACTS_PER_ITEM
    assert len(ledger.data["rejected_facts"]) == 1

    # Cannot drop checklist item that already has facts.
    with pytest.raises(EvidenceError):
        ledger.set_checklist([{"id": "other", "question": "Other?", "evidence_needed": "Any."}])


def test_confidential_quarantine_withdraws_facts_and_blocks_citations(tmp_path):
    ledger = _base_ledger(tmp_path)
    ledger.register_document("memo", pages=["Internal counsel note: do not disclose settlement target."])
    fact = ledger.record_fact("sla_terms", "memo", 1, "do not disclose settlement target", "Internal note")
    assert fact["id"] == "F1"
    assert ledger.data["checklist"]["sla_terms"]["status"] == "proven"

    ledger.flag_confidential("memo", "Privileged internal memo")
    assert ledger.data["facts"] == []
    assert ledger.data["checklist"]["sla_terms"]["status"] == "open"

    with pytest.raises(EvidenceError):
        ledger.register_document("memo", pages=["Attempt re-register"])
    with pytest.raises(EvidenceError):
        ledger.mark_read(["memo"])
    with pytest.raises(EvidenceError):
        ledger.record_fact("sla_terms", "memo", 1, "do not disclose settlement target", "Retry")

    # Next fact ID skips withdrawn F1.
    ledger.register_document("pub", pages=["Public SLA promises 99.9% uptime annually."])
    next_fact = ledger.record_fact("sla_terms", "pub", 1, "Public SLA promises 99.9% uptime", "Public SLA")
    assert next_fact["id"] == "F2"

    # Citing quarantined doc is rejected by verify_report_rules.
    check = ledger.verify_report_rules({
        "conclusion": "Done",
        "findings": [
            {"item": "sla_terms", "status": "proven", "summary": "OK", "citations": [{"document_id": "memo", "page": 1, "quote": "do not disclose settlement target"}]},
            {"item": "notice_sent", "status": "not_proven", "summary": "Missing", "citations": []},
        ],
        "gaps": "",
    })
    assert check["passed"] is False
    assert any("confidential" in msg for msg in check["feedback"])


def test_escalation_integrity_gate_report_refusals_and_signoff(tmp_path):
    ledger = _base_ledger(tmp_path)
    ledger.register_document("sla", pages=["Uptime target is 99.9% per calendar month."], mark_read=True)
    ledger.register_document("notice", pages=["Notice dated 2026-01-10 terminating contract."], mark_read=False)
    ledger.record_fact("sla_terms", "sla", 1, "Uptime target is 99.9% per calendar month", "99.9% target")

    # Escalation blocked while non-confidential 'notice' is unread.
    with pytest.raises(EvidenceError, match="notice"):
        ledger.request_evidence("notice_sent", "Need original signed PDF")

    ledger.mark_read(["notice"])
    ledger.record_fact("notice_sent", "notice", 1, "Notice dated 2026-01-10 terminating contract", "Notice dated")

    # Integrity check required for notice_sent; unclear check creates flag and blocks proven.
    ledger.record_integrity_check("notice", 1, "Director", "unclear", reason="Smudged ink")
    assert any(f["kind"] == "integrity" and f["review"] == "pending" for f in ledger.data["flags"])

    bad_report = {
        "conclusion": "Draft",
        "findings": json.dumps([
            {"item": "sla_terms", "status": "proven", "summary": "Target is 99.9%", "citations": [{"document_id": "sla", "page": 1, "quote": "Uptime target is 99.9% per calendar month"}]},
            {"item": "notice_sent", "status": "proven", "summary": "Signed", "citations": [{"document_id": "notice", "page": 1, "quote": "Notice dated 2026-01-10 terminating contract"}]},
        ]),
        "gaps": [],
    }
    first = ledger.file_report(bad_report)
    assert first["filed"] is False
    assert any("consistent" in p for p in first["problems"])

    # Two more refusals trigger escalation (rule=report_refused).
    assert ledger.file_report(bad_report)["filed"] is False
    third = ledger.file_report(bad_report)
    assert third["filed"] is False
    assert third["escalated"] is True
    assert ledger.open_requests()[0]["rule"] == "report_refused"

    # Answer request, record consistent integrity check, and file clean report.
    ledger.answer_request(third["request"], "Verified wet signature against archive.")
    ledger.record_integrity_check("notice", 1, "Director", "consistent", reference_document_id="sla", reference_page=1)
    filed = ledger.file_report(bad_report)
    assert filed["filed"] is True
    assert filed["status"] == "awaiting_signoff"

    reviewed = ledger.review_report(True, notes="Approved by reviewer")
    assert reviewed["status"] == "approved"
    assert all(f["review"] == "confirmed" for f in ledger.data["flags"])

    # Atomic JSON persisted with audit log actors.
    reloaded = EvidenceLedger(tmp_path, "audit-1")
    actors = {entry["actor"] for entry in reloaded.data["audit"]}
    assert {"runtime", "agent", "verification", "human"}.issubset(actors)


def test_claim_and_checklist_llm_verifiers():
    report = {
        "conclusion": "Summary",
        "findings": [
            {
                "item": "sla_terms",
                "status": "proven",
                "summary": "Vendor guarantees 100% uptime and full refunds.",
                "citations": [{"document_id": "sla", "page": 1, "quote": "Vendor targets 99.9% uptime."}],
            }
        ],
        "gaps": "",
    }
    bad = verify_claims_against_quotes(
        report,
        lambda _p: json.dumps({"unsupported": [{"item": "sla_terms", "reason": "Quote says 99.9% target, not 100% guarantee."}]}),
    )
    assert bad["passed"] is False
    assert "99.9%" in bad["feedback"][0]

    broken = verify_claims_against_quotes(report, lambda _p: "not-json")
    assert broken["passed"] is False

    cov = verify_checklist_coverage(
        [{"id": "sla_terms", "question": "SLA?", "evidence_needed": "Clause"}],
        ["SLA terms", "Termination notice"],
        lambda _p: json.dumps({"covered": [True, False], "feedback": "Check termination notice requirements."}),
    )
    assert cov == {"passed": False, "score": 0.5, "feedback": "Check termination notice requirements."}


def test_evidence_ledger_tool_and_skill_safety(tmp_path):
    from skills.loader import SkillLoader
    from security.prompt_guard import scan_untrusted_text
    from tools.arani_tools import build_registry

    reg = build_registry(workspace_root=str(tmp_path))
    assert "evidence_ledger" in {t["name"] for t in reg.list_tools()}

    reg.execute("evidence_ledger", {
        "operation": "set_checklist",
        "run_id": "tool-run",
        "items": [{"id": "term_check", "question": "Term length?", "evidence_needed": "Term clause"}],
    })
    reg.execute("evidence_ledger", {
        "operation": "register_document",
        "run_id": "tool-run",
        "document_id": "agreement",
        "pages": ["Initial term is twenty-four (24) months from Effective Date."],
    })
    fact = reg.execute("evidence_ledger", {
        "operation": "record_fact",
        "run_id": "tool-run",
        "item": "term_check",
        "document_id": "agreement",
        "page": 1,
        "quote": "twenty-four (24) months from Effective Date",
        "claim": "24-month initial term",
    })
    assert fact["ok"] is True
    assert fact["fact"]["progress"]["proven"] == 1
    assert (tmp_path / "evidence_ledgers" / "tool-run.json").is_file()

    skill_path = Path(__file__).resolve().parents[1] / "skills" / "library" / "evidence-audit" / "SKILL.md"
    content = skill_path.read_text(encoding="utf-8")
    assert len(content) < 12000
    assert scan_untrusted_text(content) == []
    loaded = SkillLoader(skill_path.parents[1]).load("evidence-audit")
    assert loaded is not None
    assert loaded.name == "evidence-audit"
