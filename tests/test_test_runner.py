import os
import subprocess
import threading
from pathlib import Path

import pytest

from tools.test_runner import AraniTestRunner, TestRunnerError


def test_disabled_runner_blocks_execution(tmp_path):
    runner = AraniTestRunner(tmp_path, enabled=False)
    assert "disabled" in runner.run_pytest().lower()


def test_workspace_escape_is_blocked(tmp_path):
    runner = AraniTestRunner(tmp_path)
    with pytest.raises(TestRunnerError):
        runner.run_pytest(relative_path="../outside")


def test_missing_test_target_rejected(tmp_path):
    (tmp_path / "project").mkdir()
    runner = AraniTestRunner(tmp_path)
    with pytest.raises(TestRunnerError):
        runner.run_pytest(relative_path="project", test_path="missing")


def test_test_target_must_exist(tmp_path):
    runner = AraniTestRunner(tmp_path)
    with pytest.raises(TestRunnerError):
        runner.run_pytest(test_path="not_here")


def test_timeout_is_capped_at_30_seconds(tmp_path):
    runner = AraniTestRunner(tmp_path, timeout_seconds=1000)
    assert runner.timeout_seconds == 30


def test_timeout_is_at_least_one_second(tmp_path):
    runner = AraniTestRunner(tmp_path, timeout_seconds=0)
    assert runner.timeout_seconds == 1


def test_output_cap_is_bounded(tmp_path):
    runner = AraniTestRunner(tmp_path, max_output_bytes=1000000)
    assert runner.max_output_bytes == 24000


def test_fixed_command_no_shell(monkeypatch, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    testdir = project / "tests"
    testdir.mkdir()

    captured = {}

    class FakePipe:
        def read(self, _n):
            return b""
        def close(self):
            pass

    class FakeProcess:
        def __init__(self, command, **kwargs):
            captured["command"] = command
            captured.update(kwargs)
            self.stdout = FakePipe()
            self.stderr = FakePipe()
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    monkeypatch.setattr(subprocess, "Popen", FakeProcess)
    runner = AraniTestRunner(tmp_path)
    result = runner.run_pytest(relative_path="project", test_path="tests")

    assert captured["shell"] is False
    assert captured["cwd"] == str(project.resolve())
    assert captured["command"][0] == "uv"
    assert "--locked" in captured["command"]
    assert "-m" in captured["command"]
    assert "pytest" in captured["command"]
    assert "PASSED" in result


def test_cancellation_kills_an_active_pytest_process(monkeypatch, tmp_path):
    project = tmp_path / "project"
    (project / "tests").mkdir(parents=True)
    cancel_event = threading.Event()
    cancel_event.set()
    process_state = {"killed": False}

    class FakePipe:
        def read(self, _n):
            return b""

        def close(self):
            pass

    class FakeProcess:
        def __init__(self, _command, **_kwargs):
            self.stdout = FakePipe()
            self.stderr = FakePipe()
            self.returncode = None

        def wait(self, timeout=None):
            self.returncode = -9 if process_state["killed"] else 0
            return self.returncode

        def kill(self):
            process_state["killed"] = True

    monkeypatch.setattr(subprocess, "Popen", FakeProcess)
    result = AraniTestRunner(tmp_path).run_pytest(
        relative_path="project",
        test_path="tests",
        cancel_event=cancel_event,
    )
    assert process_state["killed"] is True
    assert "PYTEST STATUS: CANCELLED" in result


def test_project_symlink_escape_rejected_when_supported(tmp_path):
    outside = tmp_path.parent / "outside_test_runner"
    outside.mkdir(exist_ok=True)
    marker = outside / "test_escape.py"
    marker.write_text("def test_escape(): pass", encoding="utf-8")
    link = tmp_path / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation unavailable on this system")

    runner = AraniTestRunner(tmp_path)
    with pytest.raises(TestRunnerError):
        runner.run_pytest(relative_path="link", test_path="test_escape.py")


def test_real_pytest_smoke_run(tmp_path):
    project = tmp_path / "sample"
    tests_dir = project / "tests"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test_smoke.py").write_text(
        "def test_smoke():\n    assert 2 + 2 == 4\n",
        encoding="utf-8",
    )
    runner = AraniTestRunner(tmp_path, timeout_seconds=10)
    result = runner.run_pytest(relative_path="sample", test_path="tests")
    assert "PYTEST STATUS: PASSED" in result
    assert "1 passed" in result
