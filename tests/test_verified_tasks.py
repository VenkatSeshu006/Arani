from datetime import datetime, timezone, timedelta

import pytest

from core.pi_runtime import PiAgentRuntime
from core.verified_tasks import _python_module, series_request
from core.scheduler.store import SchedulerStore
from tools.filesystem import AraniFilesystem, WorkspaceViolationError
from tools.registry import ToolRegistry
from tools.workspace_workflows import WorkspaceWorkflows, execute_check
from tests.acceptance import benchmark_tasks as tasks


def offline(tmp_path):
    def fail():
        pytest.fail("Deterministic requests must not initialize a model")

    return PiAgentRuntime(
        arani_root=tmp_path, llm_factory=fail,
        config={"workspace": {"root": str(tmp_path)}, "scheduler_db": str(tmp_path / "jobs.db")},
    )


def test_script_readme_checks_draft_before_writing(tmp_path):
    from unittest.mock import Mock
    (tmp_path / "hello.py").write_text("print('hello')")
    model = Mock()
    draft = "# Hello\n## Setup\nPython\n## Usage\npython hello.py\n## Output\nhello"
    model.chat.side_effect = ["No sections", draft]
    runtime = PiAgentRuntime(llm=model, config={"workspace": {"root": str(tmp_path)}})
    prompt = "Generate docs/README.md for hello.py"
    target = tmp_path / "docs/README.md"
    assert runtime.run(prompt)["status"] == "incomplete"
    assert not target.exists()
    assert runtime.run(prompt)["status"] == "completed"
    assert target.read_text() == draft


def task_by_id(key):
    return next(t for t in tasks.BENCHMARK_TASKS if t.task_id == key)


@pytest.mark.parametrize("key", ["auto_001", "auto_002", "auto_003", "auto_004", "auto_005"])
def test_automation_without_model(tmp_path, monkeypatch, key):
    monkeypatch.setattr(tasks, "BENCH_ROOT", tmp_path / "_bench")
    task = task_by_id(key)
    folder = tasks.BENCH_ROOT / key
    folder.mkdir(parents=True)
    if task.setup:
        task.setup(folder)
    result = offline(tmp_path).run(task.prompt)
    assert result["status"] == "completed", result
    jobs = SchedulerStore(tmp_path / "jobs.db").list_jobs()
    assert task.check(result["answer"], {"scheduled_jobs": [j.to_dict() for j in jobs]})
    if key == "auto_002":
        repeated = execute_check(AraniFilesystem(tmp_path), jobs[0].metadata)
        assert "already_reported" in repeated


def test_batch_validation_and_conflict_preserve_originals(tmp_path):
    fs = AraniFilesystem(tmp_path)
    flow = WorkspaceWorkflows(fs, tmp_path / "jobs.db")
    fs.write_file("in/first.txt", "one")
    fs.write_file("in/second.txt", "two")
    fs.write_file("in/converted/first.json", '{"text":"wrong"}')
    fs.write_file("in/archive/second.txt", "original")
    with pytest.raises(ValueError):
        flow.archive_text("in", 3)
    assert flow.archive_text("in", 2)["processed"] == 0
    assert fs.read_file("in/first.txt") == "one"
    assert fs.read_file("in/second.txt") == "two"
    assert fs.read_file("in/archive/second.txt") == "original"
    with pytest.raises(WorkspaceViolationError):
        flow.archive_text("../outside", 1)


@pytest.mark.parametrize("key", ["data_003", "data_004", "data_005"])
def test_calculations_use_real_tools(tmp_path, key):
    task = task_by_id(key)
    result = offline(tmp_path).run(task.prompt)
    assert result["status"] == "completed"
    assert task.check(result["answer"], result)
    assert len(result["tool_calls"]) == 1


def test_series_matching_is_bounded():
    assert series_request("Calculate the median of [8,9,10] and [1,2,3]") is None
    assert series_request("Forecast sales from 10,20,30 and save a file") is None
    assert series_request("Find sample standard deviation of [1,2,3]") is None


def test_function_boundary_examples_and_rejected_actions():
    prompt = task_by_id("code_002").prompt
    draft = "Example:\n~~~python\ndef search(a, x):\n    return -1\n~~~\n~~~json\n{}\n~~~".replace("~~~", chr(96)*3)
    _, tests = _python_module(draft, "search", prompt)
    assert "search([], 1)" in tests
    assert "9) == 4" in tests
    with pytest.raises(ValueError):
        _python_module("def search(a, x):\n    open('x')", "search", prompt)


def test_code_requires_actual_passing_run(tmp_path):
    calls = []
    registry = ToolRegistry()
    registry.register("write_file", "Write", lambda relative_path, content: calls.append(relative_path))
    outcomes = iter(["PYTEST STATUS: FAILED\nSTDOUT: wrong result", "PYTEST STATUS: PASSED\n1 passed"])
    registry.register("run_pytest", "Test", lambda relative_path, test_path: next(outcomes))

    class Drafts:
        def chat(self, **kwargs):
            return "def double(x):\n    return x * 2"

    result = PiAgentRuntime(llm=Drafts(), registry=registry, arani_root=tmp_path).run(
        "Write a Python function double(x). Test with x=3 (should return 6). Create a test file and run it."
    )
    assert result["status"] == "completed"
    assert len(set(calls)) == 4
    assert [call["status"] for call in result["tool_calls"] if call["tool"] == "run_pytest"] == ["failed", "success"]


def test_news_skips_old_and_duplicate_sources(monkeypatch):
    from tools.web_intelligence import WebIntelligence
    import ddgs

    class FakeNews:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def news(self, *args, **kwargs):
            return [
                {"url": f"https://example.org/{i}", "date": (datetime.now(timezone.utc)-timedelta(days=i)).isoformat(),
                 "title": "Sample"} for i in (0, 0, 3, 8, -1)
            ]

    monkeypatch.setattr(ddgs, "DDGS", FakeNews)
    result = WebIntelligence().search_news("public news")
    assert [row["url"] for row in result["results"]] == ["https://example.org/0", "https://example.org/3"]


def test_research_cites_only_tool_urls_and_refuses_empty_evidence(tmp_path):
    registry = ToolRegistry()
    evidence = [{"url": f"https://source{n}.example.org/", "title": "Evidence"} for n in range(3)]
    for name in ("web_search", "search_news"):
        registry.register(name, name, lambda query, max_results: {"success": True, "results": evidence})

    class Writer:
        def chat(self, **kwargs):
            assert kwargs["tools"] is None
            return "Source [1]. https://invented.example.org/"

    rt = PiAgentRuntime(llm=Writer(), arani_root=tmp_path, registry=registry)
    answer = rt.run("Research recycling")["answer"]
    assert "invented" not in answer
    assert all(row["url"] in answer for row in evidence)
    evidence.clear()
    assert rt.run("Research recycling")["status"] == "incomplete"


def test_comparison_requires_coverage_before_drafting(tmp_path):
    from unittest.mock import Mock
    registry = ToolRegistry()
    available = {"Alpha", "Beta"}

    def search(query, max_results):
        return {"results": [{"title": name, "url": f"https://{name}.example.org/"}
                            for name in available if query.startswith(name + " pricing")]}

    for name in ("web_search", "search_news"):
        registry.register(name, name, search)
    model = Mock()
    model.chat.return_value = "Comparison"
    runtime = PiAgentRuntime(llm=model, arani_root=tmp_path, registry=registry)
    prompt = "Research and compare providers (Alpha, Beta, Gamma) on pricing."
    result = runtime.run(prompt)
    assert result["status"] == "partial" and "Gamma" in result["answer"]
    model.chat.assert_not_called()
    available.add("Gamma")
    assert runtime.run(prompt)["status"] == "completed"
