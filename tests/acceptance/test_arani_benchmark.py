"""
Pytest-based Arani Capability Acceptance Benchmark tests.

Run with: pytest tests/acceptance/test_arani_benchmark.py -v
"""

import json

import pytest

from tests.acceptance.benchmark_tasks import BENCHMARK_TASKS, TaskCategory
from tests.acceptance.run_benchmark import BenchmarkRunner


@pytest.fixture
def benchmark_runner():
    """Create benchmark runner."""
    return BenchmarkRunner()


class TestBenchmarkTasks:
    """Verify benchmark task definitions."""

    def test_has_40_tasks(self):
        """40 tasks total (8 categories x 5 tasks)."""
        assert len(BENCHMARK_TASKS) == 40

    def test_5_per_category(self):
        """5 tasks per category."""
        for category in TaskCategory:
            count = sum(1 for t in BENCHMARK_TASKS if t.category == category)
            assert count == 5, f"{category.value} has {count} tasks, expected 5"

    def test_all_tasks_have_acceptance_criteria(self):
        """Each task has acceptance criteria."""
        for task in BENCHMARK_TASKS:
            assert task.acceptance_criteria
            assert len(task.acceptance_criteria) >= 2

    def test_task_ids_unique(self):
        """All task IDs are unique."""
        ids = [t.task_id for t in BENCHMARK_TASKS]
        assert len(ids) == len(set(ids))

    def test_task_names_unique_per_category(self):
        """Names are unique within each category."""
        for category in TaskCategory:
            tasks = [t for t in BENCHMARK_TASKS if t.category == category]
            names = [t.name for t in tasks]
            assert len(names) == len(set(names))


class TestBenchmarkRunner:
    """Test benchmark runner."""

    @pytest.mark.asyncio
    async def test_interrupted_run_keeps_completed_results(self, monkeypatch, tmp_path):
        from tests.acceptance.benchmark_tasks import TaskResult, TaskStatus

        async def execute(task, **kwargs):
            if task is BENCHMARK_TASKS[2]:
                raise RuntimeError("interrupted")
            return TaskResult(task, TaskStatus.PASSED, 1.0)

        runner = BenchmarkRunner()
        monkeypatch.setattr(runner, "execute_task", execute)
        path = tmp_path / "report.json"
        with pytest.raises(RuntimeError, match="interrupted"):
            await runner.run_all(skip_preflight=True, limit=3, checkpoint=path)
        report = json.loads(path.read_text(encoding="utf-8"))
        assert report["total_tasks"] == 2
        assert not report["passes_parity_test"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("answer", ["1425", "425.5", "-425", "4,425"])
    async def test_arithmetic_requires_exact_number(self, answer):
        runner = BenchmarkRunner()
        assert await runner.score_result(BENCHMARK_TASKS[0], "425") == 1.0
        assert await runner.score_result(BENCHMARK_TASKS[0], answer) == 0.0

    @pytest.mark.asyncio
    @pytest.mark.parametrize("raw", [{"status": "failed"}, {"result": {"status": "cancelled"}},
                                    {"status": "incomplete"}, {"status": "awaiting_approval"}])
    async def test_failure_overrides_custom_check(self, raw):
        assert await BenchmarkRunner().score_result(BENCHMARK_TASKS[0], "425", raw) == 0.0

    @pytest.mark.asyncio
    async def test_partial_and_unverified_work_cannot_pass(self):
        runner = BenchmarkRunner()
        assert await runner.score_result(BENCHMARK_TASKS[0], "425", {"status": "partial"}) == 0.5
        assert await runner.score_result(BENCHMARK_TASKS[10], "Tests passed", {"result": {"tool_calls": []}}) == 0
        assert await runner.score_result(BENCHMARK_TASKS[10], "1 passed, 2 failed") == 0
        assert await runner.score_result(BENCHMARK_TASKS[10], "1 passed, 0 failed") == 1
        assert await runner.score_result(BENCHMARK_TASKS[10], "Tests passed", {"status": "completed"}) == 0

    @pytest.mark.asyncio
    async def test_desktop_requires_matching_successful_tool(self):
        runner = BenchmarkRunner()
        for task in BENCHMARK_TASKS[-5:]:
            assert await runner.score_result(task, "Cannot click, type or capture a window screenshot") == 0
        raw = {"result": {"tool_calls": [{"tool": "mouse_click", "status": "success"}]}}
        assert await runner.score_result(BENCHMARK_TASKS[-3], "Click executed", raw) == 1
        assert await runner.score_result(BENCHMARK_TASKS[-2], "Text typed", raw) == 0

    @pytest.mark.asyncio
    @pytest.mark.parametrize("code", [0, 1])
    async def test_worker_diagnostics_are_not_answers(self, monkeypatch, tmp_path, code):
        import subprocess
        from tests.acceptance.benchmark_tasks import TaskStatus

        def broken_worker(*args, **kwargs):
            return subprocess.CompletedProcess(args, code, "", "Error on line 425")

        monkeypatch.setattr(subprocess, "run", broken_worker)
        result = await BenchmarkRunner().execute_task(BENCHMARK_TASKS[0], results_dir=tmp_path)
        assert result.status == TaskStatus.ERROR
        assert result.score == 0
        assert "line 425" in (tmp_path / "trace_conv_001_1.txt").read_text()

    @pytest.mark.asyncio
    async def test_reports_are_independent(self, monkeypatch):
        from tests.acceptance.benchmark_tasks import TaskResult, TaskStatus

        async def execute(task, **kwargs):
            return TaskResult(task, TaskStatus.PASSED, 1.0)

        runner = BenchmarkRunner()
        monkeypatch.setattr(runner, "execute_task", execute)
        first = await runner.run_all(skip_preflight=True, limit=1)
        second = await runner.run_all(skip_preflight=True, limit=2)
        assert len(first.results) == 1
        assert len(second.results) == 2
        assert not first.passes_parity_test
        assert "1/1 tasks passed" in first.print_summary()

    @pytest.mark.asyncio
    async def test_runner_creation(self):
        """Runner initializes."""
        runner = BenchmarkRunner()
        assert runner.results == []
        assert runner.start_time is None

    @pytest.mark.asyncio
    async def test_score_result_conversation(self):
        """Scoring works for conversation tasks."""
        runner = BenchmarkRunner()
        task = BENCHMARK_TASKS[0]
        output = "The answer is 425 with no calculation error."
        score = await runner.score_result(task, output)
        assert score > 0

    @pytest.mark.asyncio
    async def test_score_result_code(self):
        """Scoring works for code tasks."""
        runner = BenchmarkRunner()
        task = BENCHMARK_TASKS[10]
        output = "All tests passed successfully"
        score = await runner.score_result(task, output)
        assert score >= 0.5

    @pytest.mark.asyncio
    async def test_score_result_failed(self):
        """Failed tasks score 0."""
        runner = BenchmarkRunner()
        task = BENCHMARK_TASKS[0]
        score = await runner.score_result(task, "")
        assert score == 0.0


class TestBenchmarkIntegration:
    """Integration tests."""

    def test_benchmark_report_structure(self):
        """Report has correct structure."""
        from tests.acceptance.benchmark_tasks import BenchmarkReport, TaskResult, TaskStatus

        task = BENCHMARK_TASKS[0]
        result = TaskResult(
            task=task,
            status=TaskStatus.PASSED,
            score=1.0,
            duration_seconds=5.0,
        )
        report = BenchmarkReport(results=[result])
        assert report.total_score == 1.0
        assert report.tasks_passed == 1
        assert report.tasks_failed == 0
        assert report.tasks_partial == 0

    def test_report_parity_test(self):
        """Acceptance gate checks for >= 97%."""
        from tests.acceptance.benchmark_tasks import BenchmarkReport, TaskResult, TaskStatus

        results_pass = [
            TaskResult(
                task=BENCHMARK_TASKS[i],
                status=TaskStatus.PASSED,
                score=1.0,
                duration_seconds=10.0,
            )
            for i in range(39)
        ]
        results_pass.append(
            TaskResult(
                task=BENCHMARK_TASKS[39],
                status=TaskStatus.FAILED,
                score=0.0,
                duration_seconds=10.0,
            )
        )
        report = BenchmarkReport(results=results_pass)
        assert report.passes_parity_test  # 39/40 = 97.5%

        results_fail = [
            TaskResult(
                task=BENCHMARK_TASKS[i],
                status=TaskStatus.PASSED if i < 38 else TaskStatus.FAILED,
                score=1.0 if i < 38 else 0.0,
                duration_seconds=10.0,
            )
            for i in range(40)
        ]
        report2 = BenchmarkReport(results=results_fail)
        assert not report2.passes_parity_test  # 38/40 = 95% < 97%

    def test_report_category_scores(self):
        """Category scoring works."""
        from tests.acceptance.benchmark_tasks import BenchmarkReport, TaskResult, TaskStatus

        results = [
            TaskResult(
                task=BENCHMARK_TASKS[i],
                status=TaskStatus.PASSED,
                score=1.0,
                duration_seconds=10.0,
            )
            for i in range(40)
        ]
        report = BenchmarkReport(results=results)
        scores = report.category_scores()
        for category in TaskCategory:
            assert category.value in scores
            assert scores[category.value] == 1.0

    def test_report_serialization(self):
        """Report can be serialized to JSON."""
        from tests.acceptance.benchmark_tasks import BenchmarkReport, TaskResult, TaskStatus

        result = TaskResult(
            task=BENCHMARK_TASKS[0],
            status=TaskStatus.PASSED,
            score=1.0,
            duration_seconds=5.0,
        )
        report = BenchmarkReport(results=[result])
        data = report.to_dict()
        assert "timestamp" in data
        assert "total_score" in data
        assert "tasks_passed" in data
        assert "results" in data
        assert len(data["results"]) == 1


class TestBenchmarkTaskVariety:
    """Verify benchmark covers different scenarios."""

    def test_covers_all_categories(self):
        """All 8 categories covered."""
        categories = set(t.category for t in BENCHMARK_TASKS)
        assert len(categories) == 8
        assert all(cat in categories for cat in TaskCategory)

    def test_complexity_variety(self):
        """Tasks have varying complexity."""
        durations = [t.expected_duration_seconds for t in BENCHMARK_TASKS]
        assert min(durations) <= 10
        assert max(durations) >= 20
        assert len(set(durations)) > 3

    def test_real_world_scenarios(self):
        """Tasks reflect real-world usage."""
        prompts = [t.prompt for t in BENCHMARK_TASKS]
        all_text = " ".join(prompts).lower()
        assert "file" in all_text or "create" in all_text
        assert "function" in all_text or "code" in all_text
        assert "data" in all_text or "analyze" in all_text
        assert "report" in all_text or "document" in all_text
