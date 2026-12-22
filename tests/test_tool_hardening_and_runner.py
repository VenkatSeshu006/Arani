"""Tests for csv_summary hardening, organize_by_extension defaults, file_002 numeric check, and --repeat runner."""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace

import pytest

import tests.acceptance.benchmark_tasks as bt
from tests.acceptance.run_benchmark import BenchmarkRunner
from tools.file_recipes import FileRecipes
from tools.filesystem import AraniFilesystem
from tools.arani_tools import build_registry


def test_csv_summary_required_args_missing_column_and_formatted_output(tmp_path):
    fs = AraniFilesystem(workspace_root=str(tmp_path))
    recipes = FileRecipes(fs)
    sig = inspect.signature(recipes.csv_summary)
    assert sig.parameters["relative_path"].default is inspect.Parameter.empty
    assert sig.parameters["value_column"].default is inspect.Parameter.empty

    (tmp_path / "big.csv").write_text("date,product,amount\n2026-01-01,A,25569.8\n", encoding="utf-8")
    hint = recipes.csv_summary("big.csv", value_column="wrong_col")
    assert "Columns: date, product, amount." in hint
    assert "Pass value_column" in hint

    res = recipes.csv_summary("big.csv", value_column="amount", group_column="product")
    assert res["sum"] == "25,569.80"
    assert res["mean"] == "25,569.80"
    # Auto-detects categorical group column when group_column is omitted
    res_auto = recipes.csv_summary("big.csv", value_column="amount")
    assert res_auto["top_groups"] == [{"group": "A", "total": "25,569.80"}]

    reg = build_registry(workspace_root=str(tmp_path))
    tool = next(t for t in reg.list_tools() if t["name"] == "csv_summary")
    assert "Use for totals, averages and top groups of a CSV." in tool["description"]


def test_organize_by_extension_defaults_and_zero_moved_error(tmp_path):
    fs = AraniFilesystem(workspace_root=str(tmp_path))
    recipes = FileRecipes(fs)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.ts").write_text("x", encoding="utf-8")
    (inbox / "b.xlsx").write_text("x", encoding="utf-8")
    (inbox / "c.pdf").write_text("x", encoding="utf-8")

    res = recipes.organize_by_extension("inbox")
    assert res["moved"] == 3 and res["skipped"] == 0
    assert (inbox / "code" / "a.ts").is_file()
    assert (inbox / "data" / "b.xlsx").is_file()
    assert (inbox / "docs" / "c.pdf").is_file()

    (inbox / "unknown.xyz").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="no files moved"):
        recipes.organize_by_extension("inbox")


def test_file_002_numeric_check_allows_unformatted_decimals(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    t = next(x for x in bt.BENCHMARK_TASKS if x.task_id == "file_002")
    d = tmp_path / "file_002"
    d.mkdir()
    t.setup(d)
    # Compute expected values and format with 1 decimal (should still pass numeric check)
    import csv
    vals, grp = [], {}
    with (d / "sales.csv").open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            v = float(r["amount"])
            vals.append(v)
            grp[r["product"]] = grp.get(r["product"], 0.0) + v
    top3 = [p for p, _ in sorted(grp.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    out_1dec = f"Total {round(sum(vals), 1)} mean {round(sum(vals)/len(vals), 1)} top: {top3[0]}, {top3[1]}, {top3[2]}"
    # Within 0.05 might differ by >0.01 if rounded to 1 dec, so test exact 2-dec without trailing zero
    out_num = f"Total {sum(vals):.2f} mean {sum(vals)/len(vals):.2f} top: {top3[0]}, {top3[1]}, {top3[2]}"
    assert t.check(out_num, {}) is True
    assert t.check("Total 1.00 mean 1.00", {}) is False


def test_runner_repeat_and_saves_failed_trace(tmp_path, monkeypatch):
    fake_task = bt.BenchmarkTask(
        task_id="fake_001",
        category=bt.TaskCategory.FILE_OPERATIONS,
        name="Fake",
        prompt="hi",
        description="d",
        acceptance_criteria=[],
        expected_duration_seconds=5,
        check=lambda out, raw: "PASS" in out,
    )
    monkeypatch.setattr("tests.acceptance.run_benchmark.BENCHMARK_TASKS", [fake_task])
    calls = {"n": 0}

    def _fake_run(*a, **kw):
        calls["n"] += 1
        ok = calls["n"] == 2
        payload = '{"answer": "PASS", "intent": "CHAT"}' if ok else '{"answer": "FAIL", "intent": "CHAT"}'
        return SimpleNamespace(returncode=0, stdout=f"FULL_STDOUT_{calls['n']}\n@@RESULT@@{payload}\n", stderr=f"FULL_STDERR_{calls['n']}")

    monkeypatch.setattr("tests.acceptance.run_benchmark.subprocess.run", _fake_run)
    runner = BenchmarkRunner(min_timeout_seconds=10.0)
    report = asyncio.run(runner.run_all(verbose=False, skip_preflight=True, repeat=2, results_dir=tmp_path))
    assert len(report.results) == 2
    trace_file = tmp_path / "trace_fake_001_1.txt"
    assert trace_file.is_file()
    txt = trace_file.read_text(encoding="utf-8")
    assert "FULL_STDOUT_1" in txt and "FULL_STDERR_1" in txt
    assert not (tmp_path / "trace_fake_001_2.txt").exists()
