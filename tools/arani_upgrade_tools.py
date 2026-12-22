"""Narrow source-tree tools used only for explicitly requested Arani upgrades."""

from pathlib import Path
import hashlib
import shutil
import tempfile

from tools.developer_tools import DeveloperTools
from tools.filesystem import AraniFilesystem
from tools.registry import CancellationSignal
from tools.test_runner import AraniTestRunner, pytest_passed


class AraniUpgradeTools:
    SOURCE_ROOTS = {"agents", "core", "integrations", "tests", "tools"}

    def __init__(
        self, arani_root: str | Path, test_enabled: bool = True, timeout_seconds: int = 30
    ):
        self.arani_root = Path(arani_root).resolve()
        self.filesystem = AraniFilesystem(str(self.arani_root))
        self.developer = DeveloperTools(self.filesystem)
        self.test_runner = AraniTestRunner(
            self.arani_root,
            enabled=test_enabled,
            timeout_seconds=timeout_seconds,
        )

    def resolve_target(self, relative_path: str) -> Path:
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise ValueError("relative_path must be a non-empty path")
        normalized = relative_path.replace("\\", "/")
        target = self.filesystem._resolve(normalized)
        resolved_relative = target.relative_to(self.arani_root).as_posix()
        parts = Path(resolved_relative).parts
        allowed = (
            resolved_relative == "arani.py"
            or (len(parts) >= 2 and parts[0] in self.SOURCE_ROOTS)
        )
        if not allowed or target.suffix.lower() not in {".py", ".pyi"}:
            raise PermissionError(
                "Arani upgrades are limited to Python source under agents, core, "
                "integrations, tests, tools, or the top-level arani.py entrypoint."
            )
        return target

    def preview_arani_source_change(self, relative_path: str, proposed_content: str):
        target = self.resolve_target(relative_path)
        normalized = target.relative_to(self.arani_root).as_posix()
        return self.developer.preview_file_change(normalized, proposed_content)

    def safe_write_arani_source(
        self,
        relative_path: str,
        content: str,
        expected_current_sha256: str | None = None,
    ):
        target = self.resolve_target(relative_path)
        normalized = target.relative_to(self.arani_root).as_posix()
        return self.developer.safe_write_file(
            normalized,
            content,
            expected_current_sha256=expected_current_sha256,
        )

    def validate_arani_source_candidate(
        self,
        relative_path: str,
        proposed_content: str,
        test_path: str = "tests",
        cancel_event: CancellationSignal | None = None,
    ) -> dict:
        """Run selected tests against a temporary copy containing the proposal."""
        if not isinstance(proposed_content, str):
            raise TypeError("proposed_content must be a string.")
        target = self.resolve_target(relative_path)
        normalized = target.relative_to(self.arani_root).as_posix()
        if not isinstance(test_path, str) or not test_path.strip():
            raise ValueError("test_path must be a non-empty path inside Arani/tests")
        test_path = test_path.replace("\\", "/")
        if test_path != "tests" and not test_path.startswith("tests/"):
            raise PermissionError("Candidate pytest targets must be inside Arani/tests.")

        before = DeveloperTools._file_state(target)
        with tempfile.TemporaryDirectory(prefix="arani-candidate-") as temporary:
            candidate_root = Path(temporary) / "candidate"
            shutil.copytree(
                self.arani_root,
                candidate_root,
                ignore=shutil.ignore_patterns(
                    ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
                    "node_modules", "workspace", "*.db", "*.db-wal", "*.db-shm",
                ),
            )
            candidate_file = candidate_root / normalized
            candidate_file.parent.mkdir(parents=True, exist_ok=True)
            candidate_file.write_text(proposed_content, encoding="utf-8")
            runner = AraniTestRunner(candidate_root, enabled=self.test_runner.enabled, timeout_seconds=30)
            output = runner.run_pytest(".", test_path, cancel_event=cancel_event)

        return {
            "success": pytest_passed(output, require_exit=True),
            "path": normalized,
            "candidate_sha256": hashlib.sha256(proposed_content.encode("utf-8")).hexdigest(),
            "base_state": before,
            "test_path": test_path,
            "test_output": output,
            "note": "Tests ran against a temporary copy; the Arani checkout was not changed.",
        }

    def run_arani_pytest(
        self,
        test_path: str = "tests",
        cancel_event: CancellationSignal | None = None,
    ) -> str:
        if not isinstance(test_path, str) or not test_path.strip():
            raise ValueError("test_path must be a non-empty path inside Arani/tests")
        normalized = test_path.replace("\\", "/")
        if normalized != "tests" and not normalized.startswith("tests/"):
            raise PermissionError("Arani pytest targets must be inside the tests directory.")
        target = self.filesystem._resolve(normalized)
        resolved_relative = target.relative_to(self.arani_root).as_posix()
        if resolved_relative != "tests" and not resolved_relative.startswith("tests/"):
            raise PermissionError("Arani pytest targets must be inside the tests directory.")
        if target.suffix.lower() not in {".py", ""}:
            raise PermissionError("Arani pytest targets must be Python tests or a directory.")
        return self.test_runner.run_pytest(
            ".",
            normalized,
            cancel_event=cancel_event,
        )
