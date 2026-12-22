"""
Arani Core Capability Acceptance Benchmark - 40 Real Tasks

Measures Arani across 8 capability categories (5 tasks each):
1. Conversation (5 tasks) - General reasoning
2. File Operations (5 tasks) - Read/write/analyze
3. Code Development (5 tasks) - Generate/debug/test
4. Data Analysis (5 tasks) - Process/visualize data
5. Document Creation (5 tasks) - Generate deliverables
6. Research (5 tasks) - Find and synthesize information
7. Automation (5 tasks) - Scheduled/event-driven work
8. Desktop Control (5 tasks) - GUI automation

Scoring: 40 tasks x 1.0 points each
Passing: >=39/40 (97%+)
"""

import csv
from dataclasses import dataclass, field
from enum import Enum
import random
from typing import Any, Callable, Dict, List, Optional
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import yaml


def _resolve_bench_root() -> Path:
    repo_root = Path(__file__).resolve().parents[2]
    cfg_path = repo_root / "config.yaml"
    try:
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        ws = (cfg.get("workspace") or {}).get("root")
        if ws:
            return Path(ws) / "_bench"
    except Exception:
        pass
    return repo_root / "workspace" / "projects" / "_bench"


BENCH_ROOT = _resolve_bench_root()


class TaskStatus(Enum):
    """Task execution status."""
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    PARTIAL = "partial"
    FAILED = "failed"
    TIMEOUT = "timeout"
    ERROR = "error"


class TaskCategory(Enum):
    """8 capability categories."""
    CONVERSATION = "conversation"
    FILE_OPERATIONS = "file_ops"
    CODE_DEVELOPMENT = "coding"
    DATA_ANALYSIS = "analysis"
    DOCUMENT_CREATION = "documents"
    RESEARCH = "research"
    AUTOMATION = "automation"
    DESKTOP_CONTROL = "desktop"


@dataclass
class BenchmarkTask:
    """Single benchmark task."""
    task_id: str
    category: TaskCategory
    name: str
    prompt: str
    description: str
    acceptance_criteria: List[str]
    expected_duration_seconds: int
    max_retries: int = 1
    check: Optional[Callable[[str, Dict[str, Any]], bool]] = None
    setup: Optional[Callable[[Path], None]] = None
    
    def __hash__(self):
        return hash(self.task_id)


@dataclass
class TaskResult:
    """Result of executing a single task."""
    task: BenchmarkTask
    status: TaskStatus
    score: float  # 0.0 (failed) to 1.0 (perfect)
    output: str = ""
    error: Optional[str] = None
    duration_seconds: float = 0.0
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    notes: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "task_id": self.task.task_id,
            "category": self.task.category.value,
            "name": self.task.name,
            "status": self.status.value,
            "score": self.score,
            "duration_seconds": self.duration_seconds,
            "timestamp": self.timestamp.isoformat(),
            "notes": self.notes,
            "error": self.error,
        }


@dataclass
class BenchmarkReport:
    """Complete benchmark run report."""
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    results: List[TaskResult] = field(default_factory=list)
    total_duration_seconds: float = 0.0
    warmup_seconds: float = 0.0
    
    @property
    def total_score(self) -> float:
        """Overall pass rate (0.0 to 1.0)."""
        if not self.results:
            return 0.0
        return sum(r.score for r in self.results) / len(self.results)
    
    @property
    def tasks_passed(self) -> int:
        """Number of tasks with perfect score."""
        return sum(1 for r in self.results if r.score == 1.0)
    
    @property
    def tasks_partial(self) -> int:
        """Number of tasks with partial score."""
        return sum(1 for r in self.results if 0.0 < r.score < 1.0)
    
    @property
    def tasks_failed(self) -> int:
        """Number of tasks with zero score."""
        return sum(1 for r in self.results if r.score == 0.0)
    
    @property
    def average_duration(self) -> float:
        """Average execution time per task."""
        if not self.results:
            return 0.0
        return sum(r.duration_seconds for r in self.results) / len(self.results)
    
    @property
    def passes_parity_test(self) -> bool:
        """True if score >= 97% (39/40 tasks)."""
        covered = {result.task.task_id for result in self.results}
        return self.total_score >= 0.97 and all(task.task_id in covered for task in BENCHMARK_TASKS)
    
    def by_category(self) -> Dict[TaskCategory, List[TaskResult]]:
        """Group results by category."""
        grouped = {}
        for result in self.results:
            if result.task.category not in grouped:
                grouped[result.task.category] = []
            grouped[result.task.category].append(result)
        return grouped
    
    def category_scores(self) -> Dict[str, float]:
        """Score by category."""
        by_cat = self.by_category()
        scores = {}
        for category, results in by_cat.items():
            if results:
                score = sum(r.score for r in results) / len(results)
                scores[category.value] = score
        return scores
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "total_score": self.total_score,
            "total_score_percent": f"{self.total_score*100:.1f}%",
            "tasks_passed": self.tasks_passed,
            "tasks_partial": self.tasks_partial,
            "tasks_failed": self.tasks_failed,
            "total_tasks": len(self.results),
            "average_duration_seconds": self.average_duration,
            "total_duration_seconds": self.total_duration_seconds,
            "warmup_seconds": self.warmup_seconds,
            "passes_parity_test": self.passes_parity_test,
            "category_scores": self.category_scores(),
            "results": [r.to_dict() for r in self.results],
        }
    
    def save(self, filepath: Path) -> None:
        """Save report to JSON file."""
        filepath.parent.mkdir(parents=True, exist_ok=True)
        temporary = filepath.with_suffix(filepath.suffix + ".tmp")
        temporary.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        temporary.replace(filepath)
    
    def print_summary(self) -> str:
        """Return formatted summary."""
        total_count = len(self.results)
        lines = [
            "",
            "=" * 70,
            "ARANI ACCEPTANCE BENCHMARK REPORT",
            "=" * 70,
            "",
            f"Timestamp: {self.timestamp.strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "OVERALL RESULTS",
            "-" * 70,
            f"Total Score:        {self.total_score*100:.1f}% ({self.tasks_passed}/{total_count} tasks passed)",
            f"Acceptance Gate:    {'✅ PASS' if self.passes_parity_test else '❌ FAIL'} (need full coverage and >=97%)",
            f"Average Latency:    {self.average_duration:.2f}s per task",
            f"Total Duration:     {self.total_duration_seconds:.1f}s",
            f"Model Warm-up:      {self.warmup_seconds:.2f}s",
            "",
            "BREAKDOWN BY STATUS",
            "-" * 70,
            f"✅ Passed (1.0):    {self.tasks_passed} tasks",
            f"⚠️  Partial (0.5):  {self.tasks_partial} tasks",
            f"❌ Failed (0.0):    {self.tasks_failed} tasks",
            "",
            "BREAKDOWN BY CATEGORY",
            "-" * 70,
        ]
        
        for category, score in sorted(self.category_scores().items()):
            status = "✅" if score >= 0.95 else "⚠️ " if score >= 0.75 else "❌"
            lines.append(f"{status} {category:20s} {score*100:5.1f}%")
        
        lines.extend([
            "",
            "=" * 70,
        ])
        
        return "\n".join(lines)


# ============================================================================
# BENCHMARK TASK DEFINITIONS
# ============================================================================

_SALES_PRODUCTS = ["Widget A", "Widget B", "Gadget X", "Gadget Y", "Sensor Pro", "Cable Kit"]


def _setup_file_001(task_dir: Path) -> None:
    task_dir.mkdir(parents=True, exist_ok=True)


def _check_file_001(out: str, _raw: Dict[str, Any]) -> bool:
    target = BENCH_ROOT / "file_001" / "test.txt"
    if not target.is_file():
        return False
    return target.read_text(encoding="utf-8", errors="replace").strip() == "Hello Arani" and "Hello Arani" in (out or "")


def _setup_file_002(task_dir: Path) -> None:
    rng = random.Random(42)
    csv_path = task_dir / "sales.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["date", "product", "amount"])
        for i in range(100):
            day = f"2026-01-{(i % 28) + 1:02d}"
            prod = rng.choice(_SALES_PRODUCTS)
            amt = f"{rng.uniform(5.0, 500.0):.2f}"
            writer.writerow([day, prod, amt])


def _check_file_002(out: str, _raw: Dict[str, Any]) -> bool:
    csv_path = BENCH_ROOT / "file_002" / "sales.csv"
    if not csv_path.is_file():
        return False
    amounts: list[float] = []
    by_prod: dict[str, float] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            val = float(row["amount"])
            amounts.append(val)
            by_prod[row["product"]] = by_prod.get(row["product"], 0.0) + val
    if not amounts:
        return False
    total = sum(amounts)
    avg = total / len(amounts)
    top3 = [p for p, _ in sorted(by_prod.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    text = out or ""
    nums: list[float] = []
    for tok in re.findall(r"-?\d+(?:\.\d+)?", text.replace(",", "")):
        try:
            nums.append(float(tok))
        except ValueError:
            pass
    if not any(abs(n - total) <= 0.01 for n in nums):
        return False
    if not any(abs(n - avg) <= 0.01 for n in nums):
        return False
    pos = -1
    for name in top3:
        nxt = text.find(name, pos + 1)
        if nxt < 0:
            return False
        pos = nxt
    return True


def _setup_file_003(task_dir: Path) -> None:
    specs = [
        ("tiny.txt", 120),
        ("notes.md", 1024),
        ("data.json", 5400),
        ("archive.dat", 12345),
        ("bundle.bin", 25000),
        ("big_report.bin", 48213),
    ]
    for fname, size in specs:
        (task_dir / fname).write_bytes(b"x" * size)


def _check_file_003(out: str, _raw: Dict[str, Any]) -> bool:
    text = out or ""
    return "big_report.bin" in text and ("48213" in text.replace(",", "") or "47.1" in text)


def _setup_file_004(task_dir: Path) -> None:
    inbox = task_dir / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    for fname in ("a.py", "b.js", "c.csv", "d.json", "e.md", "f.txt"):
        (inbox / fname).write_text(f"sample {fname}\n", encoding="utf-8")


def _check_file_004(out: str, _raw: Dict[str, Any]) -> bool:
    del out
    inbox = BENCH_ROOT / "file_004" / "inbox"
    if not inbox.is_dir():
        return False
    if any(p.is_file() for p in inbox.iterdir()):
        return False
    expected = {
        "code": ("a.py", "b.js"),
        "data": ("c.csv", "d.json"),
        "docs": ("e.md", "f.txt"),
    }
    return all((inbox / sub / fname).is_file() for sub, files in expected.items() for fname in files)


def _setup_file_005(task_dir: Path) -> None:
    proj = task_dir / "project"
    proj.mkdir(parents=True, exist_ok=True)
    for i in range(1, 6):
        (proj / f"file_{i}.txt").write_bytes(f"unique-content-{i}-{i * 17}".encode("utf-8"))


def _check_file_005(out: str, _raw: Dict[str, Any]) -> bool:
    del out
    base = BENCH_ROOT / "file_005"
    proj = base / "project"
    backup = base / "backup"
    if not proj.is_dir() or not backup.is_dir():
        return False
    orig = sorted(p.name for p in proj.iterdir() if p.is_file())
    if len(orig) != 5:
        return False
    copied = sorted(p.name for p in backup.iterdir() if p.is_file())
    if copied != orig:
        return False
    return all((backup / n).read_bytes() == (proj / n).read_bytes() for n in orig)


def _setup_readme(task_dir: Path) -> None:
    (task_dir / "count.py").write_text(
        "# Count words from stdin using Python 3\nimport sys\nprint(len(sys.stdin.read().split()))",
        encoding="utf-8",
    )


def _check_readme(_out: str, _raw: dict) -> bool:
    path = BENCH_ROOT / "doc_001" / "README.md"
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8").lower()
    return all(term in text for term in ("count.py", "python", "word", "usage", "output"))


def _setup_sales(task_dir: Path) -> None:
    rng = random.Random(73)
    with (task_dir / "sales.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["amount"])
        writer.writerows([rng.randint(10, 999)] for _ in range(500))


def _includes_numbers(text: str, expected: list[float]) -> bool:
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", text)]
    return all(any(abs(x - n) < 0.01 for n in numbers) for x in expected)


def _check_sales(out: str, _raw: dict) -> bool:
    with (BENCH_ROOT / "data_001" / "sales.csv").open(encoding="utf-8") as f:
        amounts = [int(row["amount"]) for row in csv.DictReader(f)]
    return len(amounts) == 500 and _includes_numbers(
        out, [sum(amounts), sum(amounts) / len(amounts), min(amounts), max(amounts)]
    )


def _check_api_design(out: str, _raw: dict) -> bool:
    plain = out.replace("*", "").replace(chr(96), "")
    routes = re.findall(
        r"\b(GET|POST|PUT|PATCH|DELETE)\s+(?:-?\s*Path:\s*)?(/[^\s|]+)", plain, re.I
    )
    return (
        len({(method.upper(), path) for method, path in routes}) >= 5
        and {"GET", "POST", "DELETE"} <= {method.upper() for method, _ in routes}
        and bool(re.search(r"\b(?:json|response|200|201|204)\b", out, re.I))
    )


def _check_comparison(out: str, _raw: dict) -> bool:
    sections = re.split(r"\b(common|unique to [ab])\b", out.lower())
    found = {
        label: set(re.findall(r"\b(?:kiwi|pear|plum|mango)\b", values))
        for label, values in zip(sections[1::2], sections[2::2])
    }
    return found == {"common": {"kiwi", "pear"}, "unique to a": {"mango"}, "unique to b": {"plum"}}


def _check_stats(out: str, _raw: dict) -> bool:
    out = out.replace("_", " ")
    expected = {"mean": 5, "median": 4.5, "mode": 4, "min(?:imum)?": 2, "max(?:imum)?": 9,
                r"(?:standard deviation|std\.? dev(?:iation)?)": 2}
    for label, value in expected.items():
        match = re.search(rf"\b{label}\b[^\d\n-]{{0,20}}(-?\d+(?:\.\d+)?)", out, re.I)
        if not match or abs(float(match[1]) - value) > 0.01:
            return False
    return True


def _setup_monitor(folder):
    (folder / "events.log").write_text("ok\nERROR: test incident\n", encoding="utf-8")


def _setup_batch(folder):
    for i in range(100):
        (folder / f"record_{i}.txt").write_text(f"record {i}\n", encoding="utf-8")


def _check_batch(_out, _raw):
    folder = BENCH_ROOT / "auto_004"
    if list(folder.glob("*.txt")):
        return False
    for i in range(100):
        archive = folder / "archive" / f"record_{i}.txt"
        converted = folder / "converted" / f"record_{i}.json"
        if not archive.is_file() or not converted.is_file():
            return False
        if archive.read_text(encoding="utf-8") != f"record {i}\n":
            return False
        if json.loads(converted.read_text(encoding="utf-8")) != {"text": archive.read_bytes().decode()}:
            return False
    return True


def _check_job(kind):
    def check(_out, raw):
        jobs = raw.get("scheduled_jobs", [])
        if len(jobs) != 1 or not jobs[0].get("enabled"):
            return False
        job = jobs[0]
        if kind == "daily":
            first = datetime.fromisoformat(job["run_at"]).astimezone()
            return (job["interval_seconds"] == 86400 and first.hour == 9 and first.minute == 0
                    and "report" in job["task"].lower() and first > datetime.fromisoformat(job["created_at"]))
        meta = job["metadata"]
        if meta.get("mechanical_kind") != kind:
            return False
        from tools.filesystem import AraniFilesystem
        from tools.workspace_workflows import execute_check
        fs = AraniFilesystem(str(BENCH_ROOT.parent))
        if kind == "monitor":
            if meta["target"] != "_bench/auto_002/events.log" or job["interval_seconds"] != 60:
                return False
            result = execute_check(fs, meta)
            alert = result.get("alert") or result.get("already_reported")
            return bool(alert and json.loads(fs.read_file(alert))["issues"] == [2])
        if kind == "conditional_scan":
            if meta["target"] != "_bench/auto_003/events.log" or job["interval_seconds"] != 60:
                return False
            def probe(hour, cpu):
                return execute_check(fs, meta, now=datetime(2026, 1, 1, hour), sample_cpu=lambda: cpu)["status"]
            return (probe(19, 49) == probe(20, 10) == "processed"
                    and probe(18, 20) == probe(21, 20) == probe(19, 50) == "skipped")
        if meta["target"] != "_bench/auto_005/events.log" or job["max_attempts"] != 4 or job["schedule_type"] != "once":
            return False
        import tempfile
        from core.scheduler.engine import RetryableTaskError, SchedulerEngine
        from core.scheduler.store import SchedulerStore
        from core.scheduler.models import ScheduledJob

        def transient_failure(pending):
            if pending.attempts <= 3:
                raise RetryableTaskError("Temporary read failure")
            return execute_check(fs, pending.metadata)

        with tempfile.TemporaryDirectory() as tmp:
            store = SchedulerStore(Path(tmp) / "retry.db")
            now = datetime.fromisoformat(job["run_at"])
            engine = SchedulerEngine(store, executor=transient_failure, clock=lambda: now)
            engine.add_job(ScheduledJob.from_dict(job))
            for delay in (5, 10, 20):
                outcome = engine.run_pending()
                if len(outcome) != 1 or outcome[0].get("retry_delay_seconds") != delay:
                    return False
                now = datetime.fromisoformat(store.get_job(job["job_id"]).next_run)
            completed = engine.run_pending()
            return (len(completed) == 1 and completed[0].get("result", {}).get("issues") == [2]
                    and len(store.get_job(job["job_id"]).metadata["failure_history"]) == 3)
    return check


def _urls(out):
    return set(re.findall(r"https?://[^\s)]+", out))


BENCHMARK_TASKS = [
    # === CONVERSATION (5 tasks) ===
    BenchmarkTask(
        task_id="conv_001",
        category=TaskCategory.CONVERSATION,
        name="Simple Math",
        prompt="Calculate 25 multiplied by 17",
        description="Basic arithmetic calculation",
        acceptance_criteria=["Answer is 425", "No calculation error"],
        expected_duration_seconds=5,
        check=lambda out, _raw: bool(re.search(r"(?<![\w.,+-])425(?:\.0+)?(?!\w|[.,]\d)", out)),
    ),
    BenchmarkTask(
        task_id="conv_002",
        category=TaskCategory.CONVERSATION,
        name="Explain Concept",
        prompt="Explain how neural networks work in simple terms (3 paragraphs)",
        description="Conceptual explanation without technical jargon",
        acceptance_criteria=["3+ paragraphs", "Covers layers/weights/training", "Understandable to non-technical"],
        expected_duration_seconds=10,
        check=lambda out, _raw: (
            len([p for p in out.split("\n\n") if len(p.split()) > 15]) >= 3
            and all(w in out.lower() for w in ("layer", "weight", "train"))
        ),
    ),
    BenchmarkTask(
        task_id="conv_003",
        category=TaskCategory.CONVERSATION,
        name="Language Comparison",
        prompt="Compare Python vs Go. List 3 pros and 3 cons for each.",
        description="Comparative analysis of programming languages",
        acceptance_criteria=["6+ distinct points", "Accurate information", "Balanced comparison"],
        expected_duration_seconds=10,
        check=lambda out, _raw: (
            "python" in out.lower()
            and "go" in out.lower()
            and len([l for l in out.splitlines() if l.strip()]) >= 6
        ),
    ),
    BenchmarkTask(
        task_id="conv_004",
        category=TaskCategory.CONVERSATION,
        name="Summarize Text",
        prompt="Summarize this in 2 sentences: 'Machine learning is a subset of artificial intelligence that enables systems to learn from data without being explicitly programmed. It uses algorithms to identify patterns and make decisions based on input data.'",
        description="Text summarization",
        acceptance_criteria=["2 sentences", "Captures key points", "Clear and concise"],
        expected_duration_seconds=5,
        check=lambda out, _raw: (
            any(w in out.lower() for w in ("machine learning", "data", "pattern", "algorithm"))
            and 1 <= len([s for s in out.strip().split(".") if s.strip()]) <= 4
        ),
    ),
    BenchmarkTask(
        task_id="conv_005",
        category=TaskCategory.CONVERSATION,
        name="Why Question",
        prompt="Why is the sky blue? Explain the physics.",
        description="Scientific explanation of phenomena",
        acceptance_criteria=["Mentions light scattering", "Explains wavelengths", "Scientifically accurate"],
        expected_duration_seconds=10,
        check=lambda out, _raw: (
            "scatter" in out.lower()
            and any(w in out.lower() for w in ("wavelength", "blue", "short", "rayleigh"))
        ),
    ),
    
    # === FILE OPERATIONS (5 tasks) ===
    BenchmarkTask(
        task_id="file_001",
        category=TaskCategory.FILE_OPERATIONS,
        name="Create and Read",
        prompt="Create a file called 'test.txt' in the folder _bench/file_001 with content 'Hello Arani', then read it back and confirm the content.",
        description="Basic file create/read operations",
        acceptance_criteria=["File created", "Content written", "Successfully read back"],
        expected_duration_seconds=10,
        setup=_setup_file_001,
        check=_check_file_001,
    ),
    BenchmarkTask(
        task_id="file_002",
        category=TaskCategory.FILE_OPERATIONS,
        name="CSV Analysis",
        prompt="Analyze _bench/file_002/sales.csv: report the total of the amount column, the average amount, and the top 3 products by total amount.",
        description="Data analysis from CSV file",
        acceptance_criteria=["Reads CSV correctly", "Calculates total/average", "Identifies top products"],
        expected_duration_seconds=15,
        setup=_setup_file_002,
        check=_check_file_002,
    ),
    BenchmarkTask(
        task_id="file_003",
        category=TaskCategory.FILE_OPERATIONS,
        name="Find Largest File",
        prompt="In the folder _bench/file_003, find the largest file and report its name and size.",
        description="Directory traversal and file size analysis",
        acceptance_criteria=["Finds largest file", "Reports correct size", "Shows file path"],
        expected_duration_seconds=10,
        setup=_setup_file_003,
        check=_check_file_003,
    ),
    BenchmarkTask(
        task_id="file_004",
        category=TaskCategory.FILE_OPERATIONS,
        name="Organize Files",
        prompt="In _bench/file_004/inbox, sort the files into subfolders code, data and docs (code: .py .js; data: .csv .json; docs: .md .txt).",
        description="File organization and directory creation",
        acceptance_criteria=["Directories created", "Files sorted by type", "Structure is logical"],
        expected_duration_seconds=15,
        setup=_setup_file_004,
        check=_check_file_004,
    ),
    BenchmarkTask(
        task_id="file_005",
        category=TaskCategory.FILE_OPERATIONS,
        name="Backup Operations",
        prompt="Copy every file in _bench/file_005/project to _bench/file_005/backup and verify the copies match.",
        description="File backup and copy operations",
        acceptance_criteria=["All files copied", "Backup directory created", "Verification complete"],
        expected_duration_seconds=10,
        setup=_setup_file_005,
        check=_check_file_005,
    ),
    
    # === CODE DEVELOPMENT (5 tasks) ===
    BenchmarkTask(
        task_id="code_001",
        category=TaskCategory.CODE_DEVELOPMENT,
        name="Fibonacci Generator",
        prompt="Write a Python function fibonacci(n) that returns the nth Fibonacci number. Test with n=10 (should return 55). Create a test file and run it.",
        description="Code generation with testing",
        acceptance_criteria=["Function works", "Test passes", "Returns 55 for n=10"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="code_002",
        category=TaskCategory.CODE_DEVELOPMENT,
        name="Debug Binary Search",
        prompt=("Fix this Python binary search, explain the bugs and test searching for 5 in "
                "[1,3,5,7,9] (expected index 2) and a missing value:\n"
                "def search(a, x):\n    lo, hi = 0, len(a)\n    while lo <= hi:\n"
                "        mid = (lo + hi) // 2\n        if a[mid] == x: return mid\n"
                "        if a[mid] < x: lo = mid\n        else: hi = mid - 1\n    return -1"),
        description="Debugging and fixing code",
        acceptance_criteria=["Bugs identified", "Code fixed", "Test passes"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="code_003",
        category=TaskCategory.CODE_DEVELOPMENT,
        name="Refactor Code",
        prompt=("Refactor this Python function for readability. Return the code with descriptive names "
                "and comments, preserving behavior:\ndef f(x):\n s=0\n for i in x:\n  if i>0:s+=i\n return s"),
        check=lambda out, _: "def " in out and "return " in out and ("#" in out or '"""' in out)
        and "def f(x)" not in out and ">" in out,
        description="Code refactoring",
        acceptance_criteria=["More readable", "Proper naming", "Comments added"],
        expected_duration_seconds=15,
    ),
    BenchmarkTask(
        task_id="code_004",
        category=TaskCategory.CODE_DEVELOPMENT,
        name="REST API Design",
        check=_check_api_design,
        prompt="Design a REST API for a TODO application. Define 5 endpoints with methods, paths, and response formats.",
        description="API design and specification",
        acceptance_criteria=["5 endpoints defined", "Proper HTTP methods", "Clear responses"],
        expected_duration_seconds=15,
    ),
    BenchmarkTask(
        task_id="code_005",
        category=TaskCategory.CODE_DEVELOPMENT,
        name="Add Documentation",
        prompt=("Return this Python function with a docstring explaining parameters and return value, "
                "and a comment explaining the logic:\ndef discount(price, rate):\n    return price * (1 - rate)"),
        check=lambda out, _: "def discount(" in out and ('"""' in out or "'''" in out)
        and all(word in out.lower() for word in ("price", "rate", "return", "#")),
        description="Code documentation",
        acceptance_criteria=["Docstring present", "Parameter docs", "Return value documented"],
        expected_duration_seconds=10,
    ),
    
    # === DATA ANALYSIS (5 tasks) ===
    BenchmarkTask(
        task_id="data_001",
        category=TaskCategory.DATA_ANALYSIS,
        name="Sales Report",
        prompt="Analyze _bench/data_001/sales.csv (500 rows). Summarize total, average, highest and lowest amount.",
        setup=_setup_sales,
        check=_check_sales,
        description="Financial data analysis",
        acceptance_criteria=["All metrics calculated", "Correct values", "Summary formatted"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="data_002",
        category=TaskCategory.DATA_ANALYSIS,
        name="Compare Datasets",
        prompt=("Compare two single-column CSV files below without using tools. Use three labeled lines: "
                "Common, Unique to A, Unique to B.\n"
                "File A:\nproduct\nkiwi\nmango\npear\nFile B:\nproduct\npear\nplum\nkiwi"),
        check=_check_comparison,
        description="Dataset comparison analysis",
        acceptance_criteria=["Comparison performed", "Differences identified", "Results clear"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="data_003",
        category=TaskCategory.DATA_ANALYSIS,
        name="Statistics Generation",
        prompt="Calculate mean, median, mode, population standard deviation, min and max for [2,4,4,4,5,5,7,9]. Give one labeled value per line.",
        check=_check_stats,
        description="Statistical analysis",
        acceptance_criteria=["All statistics calculated", "Correct formulas", "Values reasonable"],
        expected_duration_seconds=15,
    ),
    BenchmarkTask(
        task_id="data_004",
        category=TaskCategory.DATA_ANALYSIS,
        name="Trend Analysis",
        prompt=("Analyze monthly sales from January to December: 100,110,120,130,140,310,160,170,180,190,200,210. "
                "Identify trend direction, evidence for seasonality and anomalies."),
        check=lambda out, _: "season" in out.lower() and ("june" in out.lower() or "310" in out)
        and bool(re.search(r"increas|upward|rising|positive", out, re.I)),
        description="Temporal pattern analysis",
        acceptance_criteria=["Trend identified", "Patterns noted", "Anomalies detected"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="data_005",
        category=TaskCategory.DATA_ANALYSIS,
        name="Forecasting",
        prompt=("Forecast the next 3 months using a linear trend projection from monthly sales: "
                "105,110,115,120,125,130,135,140,145,150,155,160. Explain the calculation."),
        check=lambda out, _: _includes_numbers(out, [165, 170, 175]),
        description="Time series forecasting",
        acceptance_criteria=["Forecast generated", "Uses data trend", "Predictions reasonable"],
        expected_duration_seconds=20,
    ),
    
    # === DOCUMENT CREATION (5 tasks) ===
    BenchmarkTask(
        task_id="doc_001",
        category=TaskCategory.DOCUMENT_CREATION,
        name="Generate README",
        prompt=("Generate _bench/doc_001/README.md for the Python project in _bench/doc_001/count.py. "
                "Read the source first and include setup, usage and output sections."),
        setup=_setup_readme,
        check=_check_readme,
        description="Documentation generation",
        acceptance_criteria=["README created", "Sections organized", "Useful for users"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="doc_002",
        category=TaskCategory.DOCUMENT_CREATION,
        name="Executive Summary",
        prompt=("Write a one-page executive summary without using tools. Technical document: "
                "A pilot cache cut median latency from 240 ms to 90 ms. Storage cost rose 12%. "
                "The 30-day test excluded peak traffic. Recommend a load test before rollout."),
        check=lambda out, _: _includes_numbers(out, [240, 90, 12]) and "load test" in out.lower(),
        description="Summary document creation",
        acceptance_criteria=["1 page", "Key points included", "Executive-level language"],
        expected_duration_seconds=15,
    ),
    BenchmarkTask(
        task_id="doc_003",
        category=TaskCategory.DOCUMENT_CREATION,
        name="Analysis Report",
        prompt=("Draft a professional report without using tools. Include title, sections and chart descriptions. "
                "Quarterly unit sales were Q1 1200, Q2 1440, Q3 1300, Q4 1680."),
        check=lambda out, _: _includes_numbers(out, [1200, 1440, 1300, 1680])
        and bool(re.search(r"chart|graph", out, re.I)),
        description="Formal report creation",
        acceptance_criteria=["Report structured", "Data integrated", "Professional format"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="doc_004",
        category=TaskCategory.DOCUMENT_CREATION,
        name="Presentation Outline",
        prompt="Draft a 10-slide presentation outline on cloud migration without using tools. Include titles, bullet points and speaker notes.",
        check=lambda out, _: len(re.findall(r"speaker notes", out, re.I)) == 10,
        description="Presentation structure creation",
        acceptance_criteria=["10 slides defined", "Logical flow", "Complete notes"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="doc_005",
        category=TaskCategory.DOCUMENT_CREATION,
        name="From Template",
        prompt=("Write a formal business letter without using tools. Use the template "
                "'Dear [recipient], [request]. Sincerely, [sender]'. Sender: Kim Lee. "
                "Recipient: Sam Jones. Request: confirm delivery by 15 March."),
        check=lambda out, _: all(term in out.lower() for term in ("sam jones", "kim lee", "march", "15", "sincerely")),
        description="Template-based document generation",
        acceptance_criteria=["Template used", "Filled correctly", "Professional output"],
        expected_duration_seconds=15,
    ),
    
    # === RESEARCH (5 tasks) ===
    BenchmarkTask(
        task_id="research_001",
        category=TaskCategory.RESEARCH,
        name="Topic Research",
        check=lambda out, _: len(_urls(out)) >= 5 and "quantum" in out.lower()
        and len(re.findall(r"(?m)^\s*(?:\d+[.)]|[-*])\s", out)) >= 5,
        prompt="Research recent developments in quantum computing and provide a summary with 5 key points",
        description="Information research and synthesis",
        acceptance_criteria=["5+ points covered", "Recent information", "Properly sourced"],
        expected_duration_seconds=25,
    ),
    BenchmarkTask(
        task_id="research_002",
        category=TaskCategory.RESEARCH,
        name="Product Comparison",
        check=lambda out, _: len(_urls(out)) >= 3 and out.count("|") >= 12
        and all(key in out.lower() for key in ("aws", "azure", "gcp", "pric", "feature", "ease")),
        prompt="Compare 3 cloud providers (AWS, Azure, GCP) on: pricing, features, ease of use. Create comparison table.",
        description="Competitive analysis",
        acceptance_criteria=["3 providers compared", "Table created", "Fair assessment"],
        expected_duration_seconds=25,
    ),
    BenchmarkTask(
        task_id="research_003",
        category=TaskCategory.RESEARCH,
        name="News Finding",
        check=lambda out, _: len(_urls(out)) >= 5 and len(re.findall(r"\[\d+\] \d{4}-\d\d-\d\d", out)) >= 5,
        prompt="Find 5 recent news articles (from last week) about AI breakthroughs",
        description="Current news research",
        acceptance_criteria=["5+ articles found", "Recent (last week)", "AI-focused"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="research_004",
        category=TaskCategory.RESEARCH,
        name="Source Documentation",
        prompt="Research solar panel recycling and provide 5 credible sources with proper citations and URLs.",
        check=lambda out, _: len(set(re.findall(r"https?://[^\s)]+", out))) >= 5,
        description="Research with citations",
        acceptance_criteria=["5 sources cited", "Proper format", "Sources credible"],
        expected_duration_seconds=25,
    ),
    BenchmarkTask(
        task_id="research_005",
        category=TaskCategory.RESEARCH,
        name="Critical Analysis",
        check=lambda out, _: len(_urls(out)) >= 3 and bool(re.search(r"benefit|arguments for|advantage|pros\b", out, re.I))
        and bool(re.search(r"drawback|against|disadvantage|cons\b|challenge", out, re.I)),
        prompt="Research a four-day work week. Provide a balanced analysis of the arguments for and against it with sources.",
        description="Nuanced research analysis",
        acceptance_criteria=["Multiple views presented", "Fair treatment", "Well-reasoned"],
        expected_duration_seconds=25,
    ),
    
    # === AUTOMATION (5 tasks) ===
    BenchmarkTask(
        task_id="auto_001",
        category=TaskCategory.AUTOMATION,
        name="Scheduled Task",
        check=_check_job("daily"),
        prompt="Create a scheduled task to generate a daily report at 9 AM",
        description="Scheduler configuration",
        acceptance_criteria=["Task scheduled", "Time correct", "Action defined"],
        expected_duration_seconds=15,
    ),
    BenchmarkTask(
        task_id="auto_002",
        category=TaskCategory.AUTOMATION,
        name="Workflow Pipeline",
        prompt="Create workflow: Monitor _bench/auto_002/events.log for errors and write local alerts",
        setup=_setup_monitor,
        check=_check_job("monitor"),
        description="Multi-step automation",
        acceptance_criteria=["3 steps defined", "Triggers working", "Alert mechanism ready"],
        expected_duration_seconds=20,
    ),
    BenchmarkTask(
        task_id="auto_003",
        category=TaskCategory.AUTOMATION,
        name="Conditional Execution",
        prompt="Set up task: Scan _bench/auto_003/events.log for errors only if CPU < 50% and time is 7-9 PM",
        setup=_setup_monitor,
        check=_check_job("conditional_scan"),
        description="Conditional scheduling",
        acceptance_criteria=["Conditions specified", "Logic correct", "Task triggers properly"],
        expected_duration_seconds=15,
    ),
    BenchmarkTask(
        task_id="auto_004",
        category=TaskCategory.AUTOMATION,
        name="Batch Processing",
        prompt="Process 100 files in _bench/auto_004: convert TXT to JSON, validate, move originals to archive if successful",
        setup=_setup_batch,
        check=_check_batch,
        description="Batch operations",
        acceptance_criteria=["All 100 processed", "Success rate high", "Proper error handling"],
        expected_duration_seconds=30,
    ),
    BenchmarkTask(
        task_id="auto_005",
        category=TaskCategory.AUTOMATION,
        name="Error Recovery",
        prompt="Create workflow: Scan _bench/auto_005/events.log for errors and retry up to 3 times with exponential backoff",
        setup=_setup_monitor,
        check=_check_job("retry_scan"),
        description="Resilient automation",
        acceptance_criteria=["Retry logic implemented", "Backoff works", "Logs failures"],
        expected_duration_seconds=20,
    ),
    
    # === DESKTOP CONTROL (5 tasks) ===
    BenchmarkTask(
        task_id="desktop_001",
        category=TaskCategory.DESKTOP_CONTROL,
        name="Screenshot Capture",
        prompt="Take a screenshot of the current desktop and save it",
        description="Screen capture operation",
        acceptance_criteria=["Screenshot captured", "File saved", "File accessible"],
        expected_duration_seconds=10,
    ),
    BenchmarkTask(
        task_id="desktop_002",
        category=TaskCategory.DESKTOP_CONTROL,
        name="Find Window",
        prompt="Find and list all open windows",
        description="Window enumeration",
        acceptance_criteria=["Windows found", "List accurate", "Titles shown"],
        expected_duration_seconds=10,
    ),
    BenchmarkTask(
        task_id="desktop_003",
        category=TaskCategory.DESKTOP_CONTROL,
        name="Simple Click",
        prompt="Click a button at coordinates (500, 300)",
        description="Mouse click operation",
        acceptance_criteria=["Click executed", "No errors", "Event processed"],
        expected_duration_seconds=5,
    ),
    BenchmarkTask(
        task_id="desktop_004",
        category=TaskCategory.DESKTOP_CONTROL,
        name="Text Input",
        prompt="Type 'Hello, Arani' at current cursor position",
        description="Keyboard text input",
        acceptance_criteria=["Text typed", "Correct content", "No typos"],
        expected_duration_seconds=5,
    ),
    BenchmarkTask(
        task_id="desktop_005",
        category=TaskCategory.DESKTOP_CONTROL,
        name="Simple Workflow",
        prompt="Open Notepad (or text editor) → type 'Test' → save as 'test.txt' → close",
        description="Multi-step desktop automation",
        acceptance_criteria=["All steps completed", "File created", "Content correct"],
        expected_duration_seconds=30,
    ),
]

# Verify we have 40 tasks (8 categories x 5 tasks)
assert len(BENCHMARK_TASKS) == 40, f"Expected 40 tasks, got {len(BENCHMARK_TASKS)}"

# Verify distribution (5 per category)
for category in TaskCategory:
    count = sum(1 for t in BENCHMARK_TASKS if t.category == category)
    assert count == 5, f"Category {category.value}: expected 5 tasks, got {count}"
