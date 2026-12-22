"""Tests for deterministic file tools (`tools/file_recipes.py`) using tmp_path."""

from __future__ import annotations

import pytest

from tools.file_recipes import FileRecipes
from tools.filesystem import AraniFilesystem, WorkspaceViolationError


def test_largest_file_and_path_escape_refusal(tmp_path):
    fs = AraniFilesystem(workspace_root=str(tmp_path))
    recipes = FileRecipes(fs)
    sub = tmp_path / "box"
    sub.mkdir()
    (sub / "small.txt").write_bytes(b"a" * 100)
    (sub / "big.bin").write_bytes(b"b" * 48213)

    res = recipes.largest_file("box")
    assert res["name"] == "big.bin"
    assert res["relative_path"] == "box/big.bin"
    assert res["size_bytes"] == 48213
    assert "KB" in res["human_size"]

    with pytest.raises(WorkspaceViolationError):
        recipes.largest_file("../outside")


def test_csv_summary_with_quoted_fields(tmp_path):
    fs = AraniFilesystem(workspace_root=str(tmp_path))
    recipes = FileRecipes(fs)
    (tmp_path / "sales.csv").write_text(
        'date,product,amount\n'
        '2026-01-01,"Widget, Pro",100.00\n'
        '2026-01-02,"Widget, Pro",50.00\n'
        '2026-01-03,Cable,30.00\n'
        '2026-01-04,Sensor,20.00\n',
        encoding="utf-8",
    )
    res = recipes.csv_summary("sales.csv", value_column="amount", group_column="product", top_n=2)
    assert res["row_count"] == 4
    assert res["sum"] == "200.00"
    assert res["mean"] == "50.00"
    assert res["top_groups"] == [{"group": "Widget, Pro", "total": "150.00"}, {"group": "Cable", "total": "30.00"}]

    from tools.data_analysis import WorkspaceDataTools
    dt = WorkspaceDataTools(fs)
    agg = dt.analyze_csv("sales.csv", value_column="amount", group_column="product", top_n=2)
    assert agg["sum"] == "200.00" and agg["mean"] == "50.00" and len(agg["top_groups"]) == 2
    plain = dt.analyze_csv("sales.csv")
    assert "columns" in plain and plain["row_count"] == 4


def test_copy_move_and_overwrite_approval(tmp_path):
    fs = AraniFilesystem(workspace_root=str(tmp_path))
    denied = FileRecipes(fs, approval_callback=lambda a, d: False)
    approved = FileRecipes(fs, approval_callback=lambda a, d: True)

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.txt").write_bytes(b"hello")
    out = denied.copy_path("src", "bak")
    assert out["verified"] is True and out["count"] == 1
    assert (tmp_path / "bak" / "a.txt").read_bytes() == b"hello"

    assert denied.copy_path("src", "bak", overwrite=False)["already_up_to_date"] == ["a.txt"]
    (tmp_path / "src" / "a.txt").write_bytes(b"changed")
    assert denied.copy_path("src", "bak", overwrite=False)["status"] == "conflict"
    with pytest.raises(PermissionError):
        denied.copy_path("src", "bak", overwrite=True)
    assert approved.copy_path("src", "bak", overwrite=True)["verified"] is True

    with pytest.raises(PermissionError):
        denied.move_path("src/a.txt", "bak/a.txt")
    assert approved.move_path("src/a.txt", "bak/a.txt")["destination"] == "bak/a.txt"


def test_organize_by_extension_skips_existing(tmp_path):
    fs = AraniFilesystem(workspace_root=str(tmp_path))
    recipes = FileRecipes(fs)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.py").write_text("print(1)", encoding="utf-8")
    (inbox / "c.csv").write_text("x\n1\n", encoding="utf-8")
    (inbox / "code").mkdir()
    (inbox / "code" / "existing.py").write_text("keep", encoding="utf-8")
    (inbox / "existing.py").write_text("skip", encoding="utf-8")

    res = recipes.organize_by_extension("inbox", {"code": [".py"], "data": [".csv"]})
    assert (inbox / "code" / "a.py").is_file()
    assert (inbox / "data" / "c.csv").is_file()
    assert (inbox / "code" / "existing.py").read_text(encoding="utf-8") == "keep"
    assert res["moved"] == 2 and res["skipped"] == 1
