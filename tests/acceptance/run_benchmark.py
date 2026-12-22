"""
Arani Capability Benchmark Runner

Executes the 40-task acceptance suite and measures quality score.
"""

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import time
from typing import Optional

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TASK_RUNNER = (
    "import sys, json\n"
    "from core.gateway import AraniGatewayHub\n"
    "import tempfile\n"
    "from pathlib import Path\n"
    "from core.scheduler.store import SchedulerStore\n"
    "hub = AraniGatewayHub()\n"
    "with tempfile.TemporaryDirectory() as isolated:\n"
    "    db = Path(isolated) / 'scheduler.db'\n"
    "    hub.config['scheduler_db'] = str(db)\n"
    "    r = hub.handle_request(sys.argv[1], mode=sys.argv[2])\n"
    "    if db.exists(): r['scheduled_jobs'] = [job.to_dict() for job in SchedulerStore(db).list_jobs()]\n"
    "print('@@RESULT@@' + json.dumps(r, default=str))\n"
)


def _ensure_foundry_ready() -> None:
    try:
        from core.llm import AraniLLM
        AraniLLM.ensure_foundry_ready()
    except Exception as exc:
        raise SystemExit(f"Foundry Local is not ready: {exc}")

from tests.acceptance.benchmark_tasks import (
    BENCH_ROOT,
    BENCHMARK_TASKS,
    BenchmarkTask,
    TaskResult,
    TaskStatus,
    BenchmarkReport,
)


class BenchmarkRunner:
    """Execute and score the 40-task benchmark suite."""
    
    def __init__(self, min_timeout_seconds: float = 240.0):
        self.min_timeout_seconds = float(min_timeout_seconds)
        self.results: list[TaskResult] = []
        self.start_time = None
        self.end_time = None
    
    def _warmup_local_model(self) -> float:
        t0 = time.time()
        subprocess.run(
            [
                sys.executable,
                "-c",
                "from core.llm import AraniLLM; AraniLLM(force_local=True).generate('hi', max_tokens=4)",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(_REPO_ROOT),
            env={**os.environ, "ARANI_NO_MEMORY": "1"},
            check=False,
        )
        return time.time() - t0

    async def run_all(
        self,
        verbose: bool = True,
        min_timeout_seconds: Optional[float] = None,
        limit: Optional[int] = None,
        skip_preflight: bool = False,
        repeat: int = 1,
        results_dir: Optional[Path] = None,
        checkpoint: Optional[Path] = None,
    ) -> BenchmarkReport:
        """Run all (or first `limit`) tasks `repeat` times and generate report."""
        self.results = []
        warmup_seconds = 0.0
        if not skip_preflight:
            _ensure_foundry_ready()
            warmup_seconds = await asyncio.to_thread(self._warmup_local_model)

        self.start_time = time.time()
        effective_min_timeout = (
            float(min_timeout_seconds)
            if min_timeout_seconds is not None
            else self.min_timeout_seconds
        )
        repeats = max(1, int(repeat))
        trace_dir = Path(results_dir) if results_dir is not None else (_REPO_ROOT / "results")
        tasks_to_run = BENCHMARK_TASKS[:limit] if limit and limit > 0 else BENCHMARK_TASKS
        total = len(tasks_to_run)
        
        if verbose:
            print("\n" + "=" * 70)
            print("ARANI CAPABILITY ACCEPTANCE BENCHMARK")
            print(f"Running {total} tasks x {repeats} across categories... (warm-up: {warmup_seconds:.2f}s)")
            print("=" * 70 + "\n")
        
        for i, task in enumerate(tasks_to_run, 1):
            task_runs: list[TaskResult] = []
            for run_idx in range(1, repeats + 1):
                if not skip_preflight:
                    _ensure_foundry_ready()
                result = await self.execute_task(
                    task,
                    min_timeout_seconds=effective_min_timeout,
                    run_index=run_idx,
                    results_dir=trace_dir,
                )
                task_runs.append(result)
                self.results.append(result)
                if checkpoint is not None:
                    snapshot = BenchmarkReport(
                        results=self.results,
                        total_duration_seconds=time.time() - self.start_time,
                        warmup_seconds=warmup_seconds,
                    )
                    snapshot.save(checkpoint)

            passes = sum(1 for r in task_runs if r.status == TaskStatus.PASSED)
            med_s = statistics.median(r.duration_seconds for r in task_runs)
            last_res = task_runs[-1]
            status_icon = {
                TaskStatus.PASSED: "✅",
                TaskStatus.PARTIAL: "⚠️",
                TaskStatus.FAILED: "❌",
                TaskStatus.TIMEOUT: "⏱",
                TaskStatus.ERROR: "💥",
            }.get(last_res.status, "?")
            if verbose:
                print(
                    f"[{i:2d}/{total}] {task.category.value:12s} | {task.name:20s} "
                    f"{status_icon} {passes}/{repeats} | median {med_s:6.2f}s"
                )
        
        self.end_time = time.time()
        
        # Build report
        report = BenchmarkReport(
            results=self.results,
            total_duration_seconds=self.end_time - self.start_time,
            warmup_seconds=warmup_seconds,
        )
        
        return report
    
    async def execute_task(
        self,
        task: BenchmarkTask,
        min_timeout_seconds: Optional[float] = None,
        run_index: int = 1,
        results_dir: Optional[Path] = None,
    ) -> TaskResult:
        """Execute a single task and score it."""
        start = time.time()
        effective_min_timeout = (
            float(min_timeout_seconds)
            if min_timeout_seconds is not None
            else self.min_timeout_seconds
        )
        timeout = max(effective_min_timeout, task.expected_duration_seconds * 4)
        trace_dir = Path(results_dir) if results_dir is not None else (_REPO_ROOT / "results")

        def _save_trace(stdout_txt: str, stderr_txt: str) -> None:
            trace_dir.mkdir(parents=True, exist_ok=True)
            (trace_dir / f"trace_{task.task_id}_{run_index}.txt").write_text(
                f"=== STDOUT ===\n{stdout_txt}\n=== STDERR ===\n{stderr_txt}\n",
                encoding="utf-8",
                errors="replace",
            )
        
        try:
            from tests.acceptance.benchmark_tasks import TaskCategory

            if task.setup is not None:
                task_dir = BENCH_ROOT / task.task_id
                if task_dir.exists():
                    shutil.rmtree(task_dir)
                task_dir.mkdir(parents=True, exist_ok=True)
                task.setup(task_dir)

            mode = "auto" if task.category == TaskCategory.CONVERSATION else "agent"

            try:
                proc = await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, "-c", _TASK_RUNNER, task.prompt, mode],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    cwd=str(_REPO_ROOT),
                    env={**os.environ, "ARANI_NO_MEMORY": "1"},
                )
            except subprocess.TimeoutExpired as exc:
                duration = time.time() - start
                _save_trace(str(exc.stdout or ""), str(exc.stderr or ""))
                return TaskResult(
                    task=task,
                    status=TaskStatus.TIMEOUT,
                    score=0.0,
                    output="",
                    error="Task execution timeout",
                    duration_seconds=duration,
                    notes="Exceeded maximum execution time",
                )
            line = next((l for l in reversed(proc.stdout.splitlines()) if l.startswith("@@RESULT@@")), None)
            if proc.returncode or not line:
                _save_trace(proc.stdout, proc.stderr)
                return TaskResult(
                    task=task, status=TaskStatus.ERROR, score=0.0,
                    error=f"Benchmark worker exited with code {proc.returncode}" if proc.returncode
                    else "Benchmark worker did not return a result",
                    duration_seconds=time.time() - start,
                )
            raw_result = json.loads(line[len("@@RESULT@@"):])

            if isinstance(raw_result, dict):
                if raw_result.get("answer") and raw_result.get("intent") in {"CHAT", "QUESTION", "CLARIFY"}:
                    result_text = str(raw_result["answer"])
                else:
                    nested = raw_result.get("result") if isinstance(raw_result.get("result"), dict) else raw_result
                    exec_outputs = []
                    for r in (nested.get("execution") or []):
                        if isinstance(r, dict) and r.get("output"):
                            out_val = r["output"]
                            if isinstance(out_val, dict) and out_val.get("result"):
                                exec_outputs.append(str(out_val["result"]))
                            else:
                                exec_outputs.append(str(out_val))
                    result_text = "\n".join(exec_outputs) or str(raw_result.get("answer") or "") or json.dumps(raw_result, ensure_ascii=False, default=str)
            else:
                result_text = str(raw_result or "")
            
            # Score the result
            score = await self.score_result(
                task,
                result_text,
                raw_result=raw_result if isinstance(raw_result, dict) else None,
            )
            duration = time.time() - start
            
            # Determine status
            if score == 1.0:
                status = TaskStatus.PASSED
            elif score >= 0.5:
                status = TaskStatus.PARTIAL
            else:
                status = TaskStatus.FAILED
            if status != TaskStatus.PASSED:
                _save_trace(proc.stdout, proc.stderr)
            
            return TaskResult(
                task=task,
                status=status,
                score=score,
                output=result_text[:500],  # Truncate for storage
                duration_seconds=duration,
            )
        
        except Exception as e:
            duration = time.time() - start
            return TaskResult(
                task=task,
                status=TaskStatus.ERROR,
                score=0.0,
                output="",
                error=str(e),
                duration_seconds=duration,
                notes="Execution error occurred"
            )
    
    async def score_result(
        self,
        task: BenchmarkTask,
        output: str,
        raw_result: Optional[dict] = None,
    ) -> float:
        """Score task result based on acceptance criteria.
        
        Returns:
            1.0 for perfect/all criteria met
            0.5 for partial/most criteria met
            0.0 for failed/most criteria not met
        """
        raw = raw_result or {}
        statuses = {
            str(record["status"]).strip().lower()
            for record in (raw, raw.get("result"))
            if isinstance(record, dict) and "status" in record
        }
        if statuses - {"completed", "success", "passed", "partial", "partially_completed", "needs_review"}:
            return 0.0
        score = self._score_output(task, output or "", raw)
        if statuses & {"partial", "partially_completed", "needs_review"}:
            return min(score, 0.5)
        return score

    @staticmethod
    def _score_output(task: BenchmarkTask, output: str, raw_result: dict) -> float:
        if task.check is not None:
            return 1.0 if task.check(output, raw_result) else 0.0

        if not output or len(output) < 10:
            return 0.0
        
        output_lower = output.lower()
        if "cannot connect to foundry" in output_lower or "connectionerror" in output_lower:
            return 0.0
        
        # Category-specific scoring
        if task.category.value == "conversation":
            matched = 0
            for criterion in task.acceptance_criteria:
                crit_low = criterion.lower()
                para_match = re.match(r"^(\d+)\+?\s+paragraphs?$", crit_low.strip())
                if para_match:
                    need = int(para_match.group(1))
                    paras = [p for p in re.split(r"\n\s*\n", output.strip()) if p.strip()]
                    if len(paras) >= need:
                        matched += 1
                elif crit_low in output_lower:
                    matched += 1
                elif crit_low.startswith("no ") and "error" in crit_low:
                    if "error" not in output_lower and "failed" not in output_lower:
                        matched += 1
                else:
                    nums = re.findall(r"\b\d+(?:\.\d+)?\b", crit_low)
                    if nums and all(n in output_lower for n in nums):
                        matched += 1
                    elif len(output_lower.strip()) > 80 and any(w in output_lower for w in crit_low.split() if len(w) > 4):
                        matched += 1
            if matched >= len(task.acceptance_criteria):
                return 1.0
            elif matched >= len(task.acceptance_criteria) * 0.5:
                return 0.5
            return 0.0
        
        elif task.category.value == "file_ops":
            # Check for file operation success (ignore benign "failed actions: 0" / "0 failed" summary lines)
            cleaned_out = re.sub(r"\bfailed actions:\s*0\b|\b0\s+failed\b", "", output_lower)
            success_keywords = ["created", "written", "read", "found", "copied", "deleted", "organized"]
            if any(kw in cleaned_out for kw in success_keywords) or (
                isinstance(raw_result, dict) and raw_result.get("status") == "completed"
            ):
                if any(err in cleaned_out for err in ["error", "failed", "not found", "exception"]):
                    return 0.5
                return 1.0
            return 0.0
        
        elif task.category.value == "coding":
            # Check for code execution indicators
            cleaned = re.sub(r"\b0 failed\b", "", output_lower)
            if re.search(r"\b(?:failed|failing|not tested|not run|incorrect|unsuccessful)\b", cleaned):
                return 0.0
            nested = raw_result.get("result", raw_result)
            if raw_result:
                if not isinstance(nested, dict):
                    return 0.0
                if not any(
                    isinstance(call, dict) and call.get("tool") in {"run_pytest", "execute_workspace_python", "execute_sandboxed_command"}
                    and call.get("status") == "success" for call in nested.get("tool_calls") or []
                ):
                    return 0.0
            success_indicators = ["passed", "success", "correct", "working", "✓"]
            partial_indicators = ["partial", "some", "mostly", "90%"]
            
            has_success = any(ind in output_lower for ind in success_indicators)
            has_partial = any(ind in output_lower for ind in partial_indicators)
            
            if has_success:
                return 1.0
            elif has_partial or len(output) > 500:  # Long output suggests actual work
                return 0.5
            return 0.0
        
        elif task.category.value == "analysis":
            # Check for calculated metrics
            metrics = ["total", "average", "mean", "median", "max", "min", "trend", "pattern"]
            found_metrics = sum(1 for m in metrics if m in output_lower)
            if found_metrics >= 3:
                return 1.0
            elif found_metrics >= 1:
                return 0.5
            return 0.0
        
        elif task.category.value == "documents":
            # Check for document creation
            doc_indicators = ["created", "generated", "structured", "formatted", "section"]
            if sum(1 for ind in doc_indicators if ind in output_lower) >= 2:
                return 1.0
            elif any(ind in output_lower for ind in doc_indicators):
                return 0.5
            return 0.0
        
        elif task.category.value == "research":
            # Check for research output
            research_indicators = ["found", "research", "summary", "source", "article", "information"]
            if sum(1 for ind in research_indicators if ind in output_lower) >= 3:
                return 1.0
            elif sum(1 for ind in research_indicators if ind in output_lower) >= 1:
                return 0.5
            return 0.0
        
        elif task.category.value == "automation":
            # Check for automation setup
            auto_indicators = ["scheduled", "created", "configured", "trigger", "workflow"]
            if sum(1 for ind in auto_indicators if ind in output_lower) >= 2:
                return 1.0
            elif any(ind in output_lower for ind in auto_indicators):
                return 0.5
            return 0.0
        
        elif task.category.value == "desktop":
            nested = raw_result.get("result", raw_result)
            if not isinstance(nested, dict):
                return 0.0
            successful = {
                call.get("tool") for call in nested.get("tool_calls") or []
                if isinstance(call, dict) and call.get("status") == "success"
            }
            required = {
                "desktop_001": {"screenshot_capture", "write_file"},
                "desktop_002": {"desktop_list_windows"},
                "desktop_003": {"mouse_click"},
                "desktop_004": {"keyboard_type"},
                "desktop_005": {"desktop_launch_application", "keyboard_type", "keyboard_hotkey", "desktop_close_application"},
            }.get(task.task_id)
            if required and required <= successful:
                return 1.0
        return 0.0


async def run_benchmark(
    output_file: Optional[Path] = None,
    verbose: bool = True,
    min_timeout_seconds: float = 240.0,
    limit: Optional[int] = None,
    repeat: int = 1,
) -> BenchmarkReport:
    """
    Run the complete benchmark suite.
    
    Args:
        output_file: Where to save JSON report (default: results/benchmark_<timestamp>.json)
        verbose: Print progress to console
        min_timeout_seconds: Minimum per-task timeout in seconds
        limit: Optional max number of tasks to run
        repeat: Number of times to repeat each task
    
    Returns:
        BenchmarkReport with all results
    """
    runner = BenchmarkRunner(min_timeout_seconds=min_timeout_seconds)
    if output_file is None:
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_file = Path(f"results/benchmark_{timestamp}.json")
    report = await runner.run_all(verbose=verbose, limit=limit, repeat=repeat, checkpoint=output_file)

    if verbose:
        print(report.print_summary())
        print(f"\nReport saved to: {output_file}\n")
    
    return report


def main():
    """Entry point for benchmark runner."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Arani Capability Benchmark Runner")
    parser.add_argument("--output", type=Path, default=None, help="Where to save JSON report")
    parser.add_argument("--quiet", action="store_true", help="Suppress console progress output")
    parser.add_argument(
        "--min-timeout",
        type=float,
        default=240.0,
        help="Minimum per-task timeout in seconds (default: 240.0)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max number of benchmark tasks to run",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Repeat each task N times (default: 1)",
    )
    args = parser.parse_args()

    # Run benchmark
    report = asyncio.run(
        run_benchmark(
            output_file=args.output,
            verbose=not args.quiet,
            min_timeout_seconds=args.min_timeout,
            limit=args.limit,
            repeat=args.repeat,
        )
    )

    # Exit with status based on result
    sys.exit(0 if report.passes_parity_test else 1)


if __name__ == "__main__":
    main()
