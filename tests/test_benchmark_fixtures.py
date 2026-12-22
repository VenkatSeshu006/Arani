"""Tests for file_ops benchmark fixtures and filesystem check functions (no model calls)."""

from __future__ import annotations

import csv
import shutil

import tests.acceptance.benchmark_tasks as bt


def _task(task_id: str) -> bt.BenchmarkTask:
    return next(t for t in bt.BENCHMARK_TASKS if t.task_id == task_id)


def test_readme_must_be_written(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    task = _task("doc_001")
    directory = tmp_path / task.task_id
    directory.mkdir()
    task.setup(directory)
    assert (directory / "count.py").is_file()
    contents = "Setup: Python 3\nUsage: python count.py\nOutput: word count"
    assert not task.check(contents, {})
    (directory / "README.md").write_text(contents)
    assert task.check("Created README", {})


def test_sales_report_checks_all_four_numbers(tmp_path, monkeypatch):
    from tools.file_recipes import FileRecipes
    from tools.filesystem import AraniFilesystem

    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    task = _task("data_001")
    directory = tmp_path / task.task_id
    directory.mkdir()
    task.setup(directory)
    summary = FileRecipes(AraniFilesystem(workspace_root=str(directory))).csv_summary("sales.csv", "amount")
    assert summary["row_count"] == 500
    assert task.check(str(summary), {})
    del summary["max"]
    assert not task.check(str(summary), {})


def test_design_needs_actual_routes():
    task = _task("code_004")
    assert not task.check("Successfully tested a REST API", {})
    routes = [("POST", "/todos"), ("GET", "/todos"), ("GET", "/todos/{id}"),
              ("PUT", "/todos/{id}"), ("DELETE", "/todos/{id}")]
    labeled = "\n".join(f"- **Method**: {m}\n- **Path**: `{p}`\n- **Response**: JSON" for m, p in routes)
    assert task.check(labeled, {})
    assert not task.check(labeled.replace("DELETE", "GET"), {})
    assert task.check("GET /todos\nPOST /todos\nGET /todos/{id}\n"
                      "PATCH /todos/{id}\nDELETE /todos/{id}\nJSON responses", {})


def test_analysis_checks_associate_answers_with_labels():
    comparison = "Common: pear, kiwi\nUnique to A: mango\nUnique to B: plum"
    assert _task("data_002").check(comparison, {})
    assert _task("data_002").check(comparison.replace(": ", ":\n- ").replace(", ", "\n- "), {})
    assert not _task("data_002").check(comparison.replace("Unique to A", "Unique to B"), {})
    stats = "Mean: 5\nMedian: 4.5\nMode: 4\nStandard deviation: 2\nMin: 2\nMax: 9"
    assert _task("data_003").check(stats, {})
    assert _task("data_003").check(stats.replace("Standard deviation", "population_standard_deviation"), {})
    assert not _task("data_003").check(stats.replace("Max: 9", "Max: 5"), {})


def test_file_001_fixture_and_check(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    t = _task("file_001")
    d = tmp_path / "file_001"
    t.setup(d)
    assert t.check("Hello Arani", {}) is False

    (d / "test.txt").write_text("Hello Arani\n", encoding="utf-8")
    assert t.check("Confirmed: Hello Arani", {}) is True


def test_file_002_fixture_and_check(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    t = _task("file_002")
    d = tmp_path / "file_002"
    d.mkdir(parents=True)
    assert t.check("0.00", {}) is False

    t.setup(d)
    csv_path = d / "sales.csv"
    assert csv_path.is_file()
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 100

    by_prod: dict[str, float] = {}
    vals: list[float] = []
    for r in rows:
        v = float(r["amount"])
        assert 5.0 <= v <= 500.0
        vals.append(v)
        by_prod[r["product"]] = by_prod.get(r["product"], 0.0) + v
    top3 = [p for p, _ in sorted(by_prod.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    good_out = f"Total: {sum(vals):,.2f}, Avg: {sum(vals)/len(vals):.2f}, Top: {top3[0]}, {top3[1]}, {top3[2]}"
    assert t.check(good_out, {}) is True
    assert t.check("wrong output", {}) is False


def test_file_003_fixture_and_check(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    t = _task("file_003")
    d = tmp_path / "file_003"
    d.mkdir(parents=True)
    t.setup(d)
    files = list(d.iterdir())
    assert len(files) == 6
    assert len({f.stat().st_size for f in files}) == 6
    assert (d / "big_report.bin").stat().st_size == 48213

    assert t.check("Largest: big_report.bin (48,213 bytes)", {}) is True
    assert t.check("Largest: big_report.bin (47.1 KB)", {}) is True
    assert t.check("", {}) is False


def test_file_004_fixture_and_check(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    t = _task("file_004")
    d = tmp_path / "file_004"
    t.setup(d)
    inbox = d / "inbox"
    assert sorted(p.name for p in inbox.iterdir()) == ["a.py", "b.js", "c.csv", "d.json", "e.md", "f.txt"]
    assert t.check("", {}) is False

    for sub, names in (("code", ("a.py", "b.js")), ("data", ("c.csv", "d.json")), ("docs", ("e.md", "f.txt"))):
        (inbox / sub).mkdir()
        for n in names:
            shutil.move(str(inbox / n), str(inbox / sub / n))
    assert t.check("sorted", {}) is True


def test_file_005_fixture_and_check(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "BENCH_ROOT", tmp_path)
    t = _task("file_005")
    d = tmp_path / "file_005"
    t.setup(d)
    proj = d / "project"
    assert len(list(proj.iterdir())) == 5
    assert len({p.read_bytes() for p in proj.iterdir()}) == 5
    assert t.check("", {}) is False

    backup = d / "backup"
    shutil.copytree(proj, backup)
    assert t.check("copied", {}) is True
