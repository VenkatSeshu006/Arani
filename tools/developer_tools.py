"""
Arani Developer Tools
Planning, inspection, change previews, and guarded file writes.
"""

from pathlib import Path
from datetime import datetime
import hashlib
import difflib
import re


class DeveloperTools:
    def __init__(self, filesystem):
        self.fs = filesystem

    @staticmethod
    def _file_state(target: Path) -> str:
        if not target.exists():
            return "missing"
        if target.is_file():
            return hashlib.sha256(target.read_bytes()).hexdigest()
        return "directory"

    def inspect_file(self, relative_path):
        target = self.fs._resolve(relative_path)
        if not target.exists():
            raise self.fs.not_found(relative_path)
        if not target.is_file():
            raise IsADirectoryError(relative_path)

        max_bytes = 1_000_000
        if target.stat().st_size > max_bytes:
            raise ValueError("File exceeds the 1 MB inspection limit.")

        try:
            content = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {
                "path": relative_path,
                "size_bytes": target.stat().st_size,
                "line_count": 0,
                "extension": target.suffix,
                "binary": True,
                "content": f"[Binary file ({target.suffix or 'unknown'}, {target.stat().st_size} bytes). Use format-specific tools like extract_pptx_text/extract_docx_text/analyze_xlsx to inspect.]",
            }
        return {
            "path": relative_path,
            "size_bytes": target.stat().st_size,
            "line_count": len(content.splitlines()),
            "extension": target.suffix,
            "content": content,
        }

    def read_file_range(self, relative_path: str, start_line: int = 1, end_line: int = 150) -> dict:
        """Read a bounded line range with line numbers and current SHA-256 fingerprint."""
        target = self.fs._resolve(relative_path)
        if not target.exists():
            raise self.fs.not_found(relative_path)
        if not target.is_file():
            raise IsADirectoryError(relative_path)
        if target.stat().st_size > 1_000_000:
            raise ValueError("File exceeds the 1 MB inspection limit.")

        start = max(1, int(start_line))
        end = max(start, min(int(end_line), start + 399))
        try:
            text = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {
                "path": relative_path,
                "binary": True,
                "content": f"[Binary file ({target.suffix or 'unknown'}, {target.stat().st_size} bytes). Use format-specific tools to inspect.]",
            }
        lines = text.splitlines()
        total = len(lines)
        sliced = [
            f"{idx}: {lines[idx - 1]}"
            for idx in range(start, min(end, total) + 1)
        ]
        return {
            "path": relative_path,
            "start_line": start,
            "end_line": min(end, total),
            "total_lines": total,
            "sha256": self._file_state(target),
            "content": "\n".join(sliced),
        }

    def patch_file(
        self,
        relative_path: str,
        old_text: str,
        new_text: str,
        expected_current_sha256: str | None = None,
    ) -> dict:
        """Apply an exact, unique text replacement inside a workspace file with backup and read-back verification."""
        if not isinstance(old_text, str) or not old_text:
            raise ValueError("old_text must be a non-empty string.")
        if not isinstance(new_text, str):
            raise TypeError("new_text must be a string.")
        target = self.fs._resolve(relative_path)
        if not target.exists():
            raise self.fs.not_found(relative_path)
        if not target.is_file():
            raise IsADirectoryError(relative_path)

        current = target.read_text(encoding="utf-8")
        count = current.count(old_text)
        if count == 0:
            raise ValueError(f"Exact target snippet was not found in {relative_path}.")
        if count > 1:
            raise ValueError(f"Target snippet matched {count} times in {relative_path}; provide more surrounding context.")

        updated = current.replace(old_text, new_text, 1)
        res = self.safe_write_file(
            relative_path=relative_path,
            content=updated,
            expected_current_sha256=expected_current_sha256,
        )
        res["patched"] = True
        return res

    def preview_file_change(self, relative_path, proposed_content):
        if not isinstance(proposed_content, str):
            raise TypeError("proposed_content must be a string.")

        target = self.fs._resolve(relative_path)
        current = ""
        exists = target.exists()

        if exists:
            if not target.is_file():
                raise IsADirectoryError(relative_path)
            if target.stat().st_size > 1_000_000:
                raise ValueError("Existing file exceeds the 1 MB preview limit.")
            current = target.read_text(encoding="utf-8")

        diff = list(difflib.unified_diff(
            current.splitlines(keepends=True),
            proposed_content.splitlines(keepends=True),
            fromfile=f"current/{relative_path}" if exists else "/dev/null",
            tofile=f"proposed/{relative_path}",
        ))

        return {
            "path": relative_path,
            "existing_file": exists,
            "changed": current != proposed_content,
            "diff": "".join(diff),
            "old_lines": len(current.splitlines()),
            "new_lines": len(proposed_content.splitlines()),
        }

    def safe_write_file(
        self, relative_path, content, expected_current_sha256: str | None = None
    ):
        if not isinstance(content, str):
            raise TypeError("content must be a string.")

        target = self.fs._resolve(relative_path)
        from tools.artifact_checks import check_text
        check_text(target, content)
        if target.exists() and target.is_dir():
            raise IsADirectoryError(relative_path)

        if expected_current_sha256 is not None:
            current_state = self._file_state(target)
            if current_state != expected_current_sha256:
                raise RuntimeError(
                    "File changed after approval; review the updated diff before writing."
                )

        backup_path = None
        if target.exists():
            backup_root = self.fs._resolve(".arani_backups")
            backup_root.mkdir(parents=True, exist_ok=True)
            backup_path = backup_root / Path(relative_path)
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            backup_path = backup_path.with_name(
                backup_path.name + "." + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".bak"
            )
            backup_path.write_bytes(target.read_bytes())

        target.parent.mkdir(parents=True, exist_ok=True)
        from tempfile import NamedTemporaryFile
        temp = NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8", delete=False)
        temp_path = Path(temp.name)
        target_replaced = False
        try:
            with temp:
                temp.write(content)
            if (
                expected_current_sha256 is not None
                and self._file_state(target) != expected_current_sha256
            ):
                raise RuntimeError(
                    "File changed after approval; review the updated diff before writing."
                )
            from core.checkpoints import CheckpointManager
            CheckpointManager(self.fs._resolve(".arani_checkpoints")).snapshot(
                target, reason="safe_write_file", expected_after=self._file_state(temp_path))
            temp_path.replace(target)
            target_replaced = True
            verified = target.read_text(encoding="utf-8") == content
            if not verified:
                raise IOError("Write verification failed: read-back content mismatch.")
        except Exception:
            if temp_path.exists():
                temp_path.unlink()
            if backup_path is not None and backup_path.exists():
                if target_replaced:
                    backup_path.replace(target)
                else:
                    backup_path.unlink()
            raise

        diagnostics = []
        try:
            from core.lsp_diagnostics import check_file_diagnostics
            diagnostics = check_file_diagnostics(target)
        except Exception:
            diagnostics = []

        return {
            "status": "success",
            "path": relative_path,
            "verified": True,
            "backup": str(backup_path.relative_to(self.fs.workspace_root)) if backup_path else None,
            "created_new_file": backup_path is None,
            "diagnostics": diagnostics,
        }

    @staticmethod
    def create_development_plan(task, project_path="."):
        if not isinstance(task, str) or not task.strip():
            raise ValueError("task must be a non-empty string.")

        text = task.strip()
        lower = text.lower()
        paths = sorted(set(re.findall(
            r'(?<![\w])(?:[\w.-]+[\\/])*[\w.-]+\.(?:py|js|jsx|ts|tsx|java|go|php|html|css|json|ya?ml|md|sql)',
            text,
            flags=re.IGNORECASE,
        )))

        steps = [
            {"step": 1, "phase": "Inspect", "action": "Inspect the project structure and relevant existing files; confirm current behavior and conventions."},
            {"step": 2, "phase": "Plan", "action": "Identify the implementation approach, affected files, dependencies, and compatibility considerations."},
            {"step": 3, "phase": "Implement", "action": "Make the smallest focused change; preview the diff and preserve existing behavior outside the requested scope."},
            {"step": 4, "phase": "Test", "action": "Run relevant tests or available deterministic checks; add/update tests for the change."},
            {"step": 5, "phase": "Verify", "action": "Read back changed files, review the final diff, and report completed work, test evidence, and remaining risks."},
        ]

        if any(word in lower for word in ("bug", "error", "fix", "broken", "exception", "crash")):
            steps[1]["action"] = "Reproduce or localize the failure, inspect traceback and related code, and determine a root-cause hypothesis."
            steps[2]["action"] = "Implement a targeted fix for the identified cause; avoid unrelated refactoring."
        if any(word in lower for word in ("refactor", "cleanup", "restructure", "reorganize")):
            steps[2]["action"] = "Refactor in small, reviewable changes while preserving behavior and interfaces."
        if any(word in lower for word in ("test", "pytest", "unit test", "coverage")):
            steps = [
                {"step": 1, "phase": "Inspect", "action": "Review the test layout, test configuration, and target modules."},
                {"step": 2, "phase": "Test Design", "action": "Define expected behavior, edge cases, and regression coverage."},
                {"step": 3, "phase": "Implement Tests", "action": "Add or update focused tests and fixtures."},
                {"step": 4, "phase": "Execute", "action": "Run focused tests, then the full suite if practical."},
                {"step": 5, "phase": "Verify", "action": "Review failures, test coverage gaps, and summarize test evidence."},
            ]

        criteria = [
            "Requested behavior is implemented.",
            "Changes are limited to relevant files and reviewed before writing.",
            "Existing behavior is preserved unless explicitly changed.",
            "Relevant tests/checks pass or failures are reported with evidence.",
            "Modified files are read back and verified.",
        ]

        risks = [
            "Existing code assumptions may differ from the task description.",
            "A change may affect behavior beyond the immediate target; regression checks are required.",
            "Dependencies or environment constraints may limit validation.",
        ]

        return {
            "task_title": text[:100],
            "goal": text,
            "project_path": project_path,
            "identified_files": paths,
            "steps": steps,
            "acceptance_criteria": criteria,
            "risks": risks,
        }
