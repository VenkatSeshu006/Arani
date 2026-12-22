
from pathlib import Path

import pytest

from tools.filesystem import AraniFilesystem, WorkspaceViolationError


@pytest.fixture
def arani_fs(tmp_path):
    """Create a temporary workspace for isolated testing."""
    return AraniFilesystem(workspace_root=str(tmp_path))


def test_create_directory(arani_fs):
    result = arani_fs.create_directory("demo")

    assert "created successfully" in result
    assert (arani_fs.workspace_root / "demo").is_dir()


def test_write_and_read_file(arani_fs):
    arani_fs.write_file("demo/hello.py", "print('Hello Arani')")

    content = arani_fs.read_file("demo/hello.py")

    assert content == "print('Hello Arani')"


def test_overwrite_file(arani_fs):
    arani_fs.write_file("sample.txt", "First version")
    arani_fs.write_file("sample.txt", "Updated version")

    assert arani_fs.read_file("sample.txt") == "Updated version"


def test_list_files(arani_fs):
    arani_fs.write_file("demo/a.py", "a = 1")
    arani_fs.write_file("demo/b.py", "b = 2")

    result = arani_fs.list_files("demo")

    assert "[FILE] a.py" in result
    assert "[FILE] b.py" in result


def test_reject_path_traversal(arani_fs):
    with pytest.raises(WorkspaceViolationError):
        arani_fs.read_file("../../../../Windows/win.ini")


def test_missing_file(arani_fs):
    with pytest.raises(FileNotFoundError):
        arani_fs.read_file("does_not_exist.txt")


def test_read_directory_as_file(arani_fs):
    arani_fs.create_directory("my_folder")

    with pytest.raises(IsADirectoryError):
        arani_fs.read_file("my_folder")


def test_reject_absolute_path_outside_workspace(arani_fs):
    with pytest.raises(WorkspaceViolationError):
        arani_fs.read_file("C:/Windows/win.ini")

def test_reject_symlink_escape(arani_fs):
    outside_dir = arani_fs.workspace_root.parent / "outside_workspace"
    outside_dir.mkdir(exist_ok=True)

    link = arani_fs.workspace_root / "escape_link"

    try:
        link.symlink_to(outside_dir, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation is unavailable on this system")

    with pytest.raises(WorkspaceViolationError):
        arani_fs.list_files("escape_link")

def test_reject_oversized_file_read(arani_fs):
    large_content = "x" * 1_000_001
    arani_fs.write_file("large.txt", large_content)

    with pytest.raises(ValueError, match="1 MB read limit"):
        arani_fs.read_file("large.txt")