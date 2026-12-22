import pytest
from tools.debugging import DebuggingTools


class FakeFS:
    def __init__(self, root):
        self.root = root

    def _resolve(self, relative):
        return self.root / relative


def test_analyze_error_extracts_exception_and_frames():
    error = "\n".join([
        'Traceback (most recent call last):',
        '  File "app.py", line 12, in run',
        '    import missing_package',
        'ModuleNotFoundError: No module named missing_package',
    ])
    result = DebuggingTools(FakeFS(None)).analyze_error(error)
    assert result["exception_type"] == "ModuleNotFoundError"
    assert result["frame_count"] == 1
    assert result["frames"][0]["file"] == "app.py"
    assert result["diagnostic_hints"]


def test_analyze_error_rejects_empty():
    with pytest.raises(ValueError):
        DebuggingTools(FakeFS(None)).analyze_error(" ")


def test_discover_tests_finds_python_tests_and_configs(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_example.py").write_text("def test_x(): pass")
    (tmp_path / "pytest.ini").write_text("[pytest]")
    result = DebuggingTools(FakeFS(tmp_path)).discover_tests()
    assert "tests/test_example.py" in result["test_files"]
    assert "pytest.ini" in result["config_files"]
    assert result["test_file_count"] == 1


def test_discover_tests_ignores_virtual_env(tmp_path):
    (tmp_path / ".venv" / "lib").mkdir(parents=True)
    (tmp_path / ".venv" / "lib" / "test_hidden.py").write_text("")
    result = DebuggingTools(FakeFS(tmp_path)).discover_tests()
    assert result["test_files"] == []


def test_plan_tests_bug_task_has_regression_focus():
    result = DebuggingTools.plan_tests("Fix a crash in parser")
    assert "regression test" in result["focus"][1].lower()
    assert result["execution_performed"] is False


def test_plan_tests_rejects_empty():
    with pytest.raises(ValueError):
        DebuggingTools.plan_tests("")


def test_analyze_test_results_passed():
    result = DebuggingTools.analyze_test_results("12 passed in 1.2s")
    assert result["status"] == "passed"
    assert result["counts"]["passed"] == 12


def test_analyze_test_results_failed():
    output = "2 passed, 1 failed in 0.5s\nFAILED tests/test_x.py::test_bad"
    result = DebuggingTools.analyze_test_results(output)
    assert result["status"] == "failed"
    assert result["counts"]["failed"] == 1
    assert result["failure_details"]


def test_analyze_test_results_no_tests():
    result = DebuggingTools.analyze_test_results("no tests ran")
    assert result["status"] == "no_tests"


def test_analyze_test_results_unrecognized():
    result = DebuggingTools.analyze_test_results("some arbitrary console text")
    assert result["status"] == "unrecognized"
