"""
Arani Debugging and Testing Intelligence.
Deterministic analysis only; no command execution.
"""

from pathlib import Path
import re


class DebuggingTools:
    def __init__(self, filesystem):
        self.fs = filesystem

    def analyze_error(self, error_text):
        if not isinstance(error_text, str) or not error_text.strip():
            raise ValueError("error_text must be a non-empty string.")

        text = error_text.strip()
        lines = text.splitlines()
        frames = []
        for i, line in enumerate(lines):
            match = re.match(r'\s*File "([^"]+)", line (\d+)(?:, in (.+))?', line)
            if match:
                frames.append({
                    "file": match.group(1),
                    "line": int(match.group(2)),
                    "function": match.group(3) or None,
                    "source": lines[i + 1].strip() if i + 1 < len(lines) else None,
                })

        final_line = lines[-1] if lines else text
        exception_match = re.match(r"([A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit))(?::\s*(.*))?$", final_line)
        exception_type = exception_match.group(1) if exception_match else None
        message = exception_match.group(2) if exception_match else final_line

        hints = []
        lower = text.lower()
        if "modulenotfounderror" in lower or "no module named" in lower:
            hints.append("Check whether the module is installed in the active Python environment and whether the import path is correct.")
        if "importerror" in lower:
            hints.append("Check import names, package versions, circular imports, and the active environment.")
        if "filenotfounderror" in lower or "no such file" in lower:
            hints.append("Verify the file path, working directory, and file existence.")
        if "permissionerror" in lower or "access is denied" in lower:
            hints.append("Check file permissions, ownership, and whether another process is locking the resource.")
        if "syntaxerror" in lower or "indentationerror" in lower:
            hints.append("Inspect syntax, indentation, delimiters, and the reported source location.")
        if "typeerror" in lower:
            hints.append("Check argument types, function signatures, and values passed to the failing operation.")
        if "attributeerror" in lower:
            hints.append("Check the object type and whether the referenced attribute or method exists.")
        if "keyerror" in lower or "indexerror" in lower:
            hints.append("Check key/index validity and whether the expected data structure contains the requested item.")
        if "connectionrefused" in lower or "timeout" in lower:
            hints.append("Check service availability, network configuration, endpoint, and timeout settings.")
        if "assertionerror" in lower:
            hints.append("Compare expected and actual values and inspect the test setup or behavior.")
        if not hints:
            hints.append("Inspect the final exception and traceback frames; the error text alone may not identify the root cause.")

        return {
            "exception_type": exception_type,
            "message": message,
            "frames": frames,
            "frame_count": len(frames),
            "diagnostic_hints": hints,
            "analysis_mode": "static",
        }

    def discover_tests(self, relative_path="."):
        root = self.fs._resolve(relative_path)
        if not root.exists():
            raise FileNotFoundError(relative_path)
        if not root.is_dir():
            raise NotADirectoryError(relative_path)

        ignored = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}
        test_files = []
        configs = []
        patterns = ("test_*.py", "*_test.py", "*.spec.js", "*.spec.ts", "*.test.js", "*.test.ts", "*.test.jsx", "*.test.tsx")

        for current, dirs, files in __import__("os").walk(root):
            dirs[:] = sorted(d for d in dirs if d not in ignored and not d.startswith("."))
            current_path = Path(current)
            for filename in sorted(files):
                path = current_path / filename
                rel = path.relative_to(root).as_posix()
                if any(Path(filename).match(pattern) for pattern in patterns):
                    test_files.append(rel)
                if filename in ("pytest.ini", "tox.ini", "jest.config.js", "jest.config.ts", "vitest.config.js", "vitest.config.ts", "pyproject.toml", "package.json"):
                    configs.append(rel)

        test_files = sorted(set(test_files))[:1000]
        configs = sorted(set(configs))
        frameworks = []
        if any(name.endswith(".py") for name in test_files) or any(name in configs for name in ("pytest.ini", "tox.ini")):
            frameworks.append("pytest/unittest candidate")
        if any(name.endswith((".js", ".jsx", ".ts", ".tsx")) for name in test_files) or any("jest" in name or "vitest" in name for name in configs):
            frameworks.append("JavaScript/TypeScript test candidate")

        return {
            "root": relative_path,
            "test_files": test_files,
            "test_file_count": len(test_files),
            "config_files": configs,
            "framework_candidates": frameworks,
            "truncated": len(test_files) >= 1000,
            "scan_mode": "static discovery; tests not executed",
        }

    @staticmethod
    def plan_tests(task, test_files=None):
        if not isinstance(task, str) or not task.strip():
            raise ValueError("task must be a non-empty string.")
        if test_files is not None and not isinstance(test_files, list):
            raise TypeError("test_files must be a list or None.")

        text = task.strip()
        lower = text.lower()
        if any(word in lower for word in ("bug", "fix", "error", "regression", "crash")):
            focus = [
                "Reproduce the reported failure with a focused test.",
                "Add a regression test for the root cause and boundary conditions.",
                "Verify the fix against the regression test and related tests.",
            ]
        elif any(word in lower for word in ("refactor", "cleanup", "restructure")):
            focus = [
                "Capture current behavior with characterization tests.",
                "Test public interfaces and compatibility expectations.",
                "Run regression tests after refactoring.",
            ]
        else:
            focus = [
                "Test the requested behavior and primary success path.",
                "Test invalid input, edge cases, and failure handling.",
                "Test integration points affected by the change.",
            ]

        return {
            "task": text,
            "test_strategy": "focused tests first, then broader regression tests",
            "focus": focus,
            "suggested_test_files": test_files or [],
            "acceptance_criteria": [
                "Tests assert observable behavior rather than implementation details.",
                "Success and failure paths are covered.",
                "Regression checks pass or failures are documented.",
            ],
            "execution_required": True,
            "execution_performed": False,
        }

    @staticmethod
    def analyze_test_results(output):
        if not isinstance(output, str) or not output.strip():
            raise ValueError("output must be a non-empty string.")

        text = output.strip()
        lower = text.lower()
        summary_match = re.search(
            r"(?im)^\s*(?:(\d+)\s+passed)?\s*(?:,\s*)?(?:(\d+)\s+failed)?\s*(?:,\s*)?(?:(\d+)\s+error(?:s)?)?\s*(?:,\s*)?(?:(\d+)\s+skipped)?\s*(?:,\s*)?(?:(\d+)\s+deselected)?\s*(?:in\s+[\d.]+\s*s)?\s*$",
            text
        )
        counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "deselected": 0}
        recognized = False
        if summary_match:
            values = summary_match.groups()
            counts = dict(zip(counts.keys(), [int(v or 0) for v in values]))
            recognized = any(v is not None for v in values)

        failure_details = []
        for line in text.splitlines():
            stripped = line.strip()
            if re.match(r"^(FAILED|ERROR)\s+", stripped):
                failure_details.append(stripped)
            elif re.match(r"^E\s+", stripped):
                failure_details.append(stripped)

        if "no tests ran" in lower:
            status = "no_tests"
            recognized = True
        elif counts["failed"] > 0 or counts["errors"] > 0 or failure_details or "failed" in lower and not recognized:
            status = "failed"
        elif recognized:
            status = "passed" if counts["passed"] > 0 or counts["skipped"] > 0 else "no_tests"
        else:
            status = "unrecognized"

        return {
            "status": status,
            "summary_recognized": recognized,
            "counts": counts,
            "failure_details": failure_details,
            "evidence": text[-4000:],
            "analysis_mode": "output parsing only; tests not executed",
        }
