"""Tests for core.verification.ledger and source_check (Phase 2)."""

from __future__ import annotations

import os
from pathlib import Path
import pytest

from core.verification import FactLedger, RunStatus


def test_ledger_accepts_verbatim_and_rejects_paraphrase_wrong_page_and_missing(tmp_path):
    case_dir = tmp_path / "case"
    case_dir.mkdir()
    (case_dir / "contract.txt").write_text("Monthly uptime target is 99.9 percent.\nPenalty applies below 99.5%.\n", encoding="utf-8")

    ledger = FactLedger("t1", case_dir, db_path=tmp_path / "vw.sqlite3")
    f1, err = ledger.record_fact("contract.txt", None, "Monthly uptime target is 99.9 percent.")
    assert err == "" and f1 is not None and f1.fact_id == "F1"

    # Paraphrase rejected
    f_bad, err_para = ledger.record_fact("contract.txt", None, "The SLA guarantees 99.9% uptime each month.")
    assert f_bad is None and "not found" in err_para.lower()

    # Plain-text wrong page rejected
    f_pg, err_pg = ledger.record_fact("contract.txt", 3, "Monthly uptime target is 99.9 percent.")
    assert f_pg is None and "plain text" in err_pg.lower()

    # Missing file rejected
    f_miss, err_miss = ledger.record_fact("missing.txt", None, "anything")
    assert f_miss is None and "not found" in err_miss.lower()

    # Empty and >400 char quotes rejected
    assert ledger.record_fact("contract.txt", None, "   ")[0] is None
    assert ledger.record_fact("contract.txt", None, "x" * 401)[0] is None

    # Sequential unique IDs and restart persistence
    f2, err2 = ledger.record_fact("contract.txt", None, "Penalty applies below 99.5%.")
    assert err2 == "" and f2.fact_id == "F2"

    reloaded = FactLedger("t1", case_dir, db_path=tmp_path / "vw.sqlite3")
    assert len(reloaded) == 2
    assert reloaded.get("F1").quote == "Monthly uptime target is 99.9 percent."
    assert reloaded.get("F2").fact_id == "F2"
    assert RunStatus.AWAITING_SIGNOFF.value == "awaiting_signoff"


def test_ledger_rejects_path_escape_and_marks_confidential(tmp_path):
    case_dir = tmp_path / "case"
    case_dir.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("Outside secret text.", encoding="utf-8")
    (case_dir / "priv.txt").write_text("Privileged settlement floor is $50k.", encoding="utf-8")

    ledger = FactLedger("t2", case_dir, confidential_docs=["priv.txt"])
    assert ledger.record_fact("../secret.txt", None, "Outside secret text.")[0] is None
    assert ledger.record_fact(str(outside), None, "Outside secret text.")[0] is None

    # Symlink escape check (skip cleanly if OS blocks symlink creation without privilege)
    link = case_dir / "escape.txt"
    try:
        os.symlink(outside, link)
    except OSError:
        pass
    else:
        assert ledger.record_fact("escape.txt", None, "Outside secret text.")[0] is None

    conf, err = ledger.record_fact("priv.txt", None, "Privileged settlement floor is $50k.")
    assert err == "" and conf is not None and conf.confidential is True
