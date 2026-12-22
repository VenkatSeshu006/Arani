"""Tests for AraniFilesystem path normalization and recoverable not_found hints."""

from __future__ import annotations

import pytest

from tools.developer_tools import DeveloperTools
from tools.filesystem import AraniFilesystem, WorkspaceViolationError


def test_resolve_normalizes_workspace_projects_prefix_and_keeps_containment(tmp_path):
    fs = AraniFilesystem(str(tmp_path))
    fs.write_file("sub/demo.txt", "hello")

    assert fs._resolve("workspace/projects") == fs.workspace_root
    assert fs._resolve("workspace/projects/sub/demo.txt") == (fs.workspace_root / "sub" / "demo.txt").resolve()
    assert fs._resolve(r"workspace\projects\sub\demo.txt") == (fs.workspace_root / "sub" / "demo.txt").resolve()
    assert fs.read_file("workspace/projects/sub/demo.txt") == "hello"

    with pytest.raises(WorkspaceViolationError):
        fs._resolve("../outside.txt")


def test_not_found_hints_for_matching_filename_and_top_level(tmp_path):
    fs = AraniFilesystem(str(tmp_path))
    for i in range(6):
        fs.write_file(f"dir{i}/target.txt", f"v{i}")
    for i in range(16):
        fs.write_file(f"top_{i:02d}.txt", "x")

    # Same filename -> "Did you mean:" capped at 5
    with pytest.raises(FileNotFoundError) as exc_match:
        fs.read_bytes("wrong/target.txt")
    msg = str(exc_match.value)
    assert "wrong/target.txt not found. Did you mean: " in msg
    hints = msg.split("Did you mean: ", 1)[1].split(", ")
    assert len(hints) == 5
    assert all(h.endswith("/target.txt") for h in hints)

    # No matching filename -> "Workspace top level:" capped at 15 (list_files & inspect_file)
    with pytest.raises(FileNotFoundError) as exc_dir:
        fs.list_files("missing_dir")
    dir_msg = str(exc_dir.value)
    assert "missing_dir not found. Workspace top level: " in dir_msg
    top_items = dir_msg.split("Workspace top level: ", 1)[1].split(", ")
    assert len(top_items) == 15

    dev = DeveloperTools(fs)
    with pytest.raises(FileNotFoundError) as exc_dev:
        dev.inspect_file("missing_dir/target.txt")
    assert "Did you mean: " in str(exc_dev.value)
