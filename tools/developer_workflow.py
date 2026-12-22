"""
Arani End-to-End Developer Workflow Planner.
Creates deterministic workflows; does not execute code or tools.
"""

class DeveloperWorkflow:
    @staticmethod
    def create_developer_workflow(task):
        if not isinstance(task, str) or not task.strip():
            raise ValueError("task must be a non-empty string.")

        text = task.strip()
        lower = text.lower()

        bug_task = any(w in lower for w in ("bug", "fix", "error", "crash", "broken", "exception"))
        test_task = any(w in lower for w in ("test", "testing", "pytest", "coverage"))
        refactor_task = any(w in lower for w in ("refactor", "cleanup", "restructure", "reorganize"))

        if bug_task:
            task_type = "bug_fix"
        elif test_task:
            task_type = "testing"
        elif refactor_task:
            task_type = "refactoring"
        else:
            task_type = "feature_or_development"

        steps = [
            {
                "step": 1,
                "phase": "Inspect",
                "tool": "analyze_codebase",
                "required": True,
                "purpose": "Understand project structure, stack, entry points, dependencies, and relevant files.",
            },
            {
                "step": 2,
                "phase": "Locate",
                "tool": "list_files / inspect_file / discover_tests",
                "required": True,
                "purpose": "Inspect relevant source files and identify existing tests or test configuration.",
            },
            {
                "step": 3,
                "phase": "Plan",
                "tool": "create_development_plan",
                "required": True,
                "purpose": "Produce an implementation plan, scope, risks, and acceptance criteria.",
            },
            {
                "step": 4,
                "phase": "Diagnose",
                "tool": "analyze_error",
                "required": bug_task,
                "purpose": "Analyze provided traceback or error evidence when diagnosing a defect.",
            },
            {
                "step": 5,
                "phase": "Test Design",
                "tool": "plan_tests",
                "required": True,
                "purpose": "Identify focused test cases, regression cases, and edge conditions.",
            },
            {
                "step": 6,
                "phase": "Change Preview",
                "tool": "preview_file_change",
                "required": True,
                "purpose": "Review proposed modifications before writing; avoid unrelated changes.",
            },
            {
                "step": 7,
                "phase": "Implement",
                "tool": "safe_write_file",
                "required": True,
                "purpose": "Apply the reviewed change with backup and read-back verification.",
            },
            {
                "step": 8,
                "phase": "Validate",
                "tool": "inspect_file / discover_tests",
                "required": True,
                "purpose": "Read back changed files, confirm the expected content, and locate relevant tests.",
            },
            {
                "step": 9,
                "phase": "Test",
                "tool": "analyze_test_results",
                "required": True,
                "purpose": "Evaluate supplied test execution output; report only evidence-supported results.",
            },
            {
                "step": 10,
                "phase": "Final Review",
                "tool": "read_file / inspect_file",
                "required": True,
                "purpose": "Review final changes, verification evidence, failures, and remaining risks before reporting.",
            },
        ]

        if test_task:
            steps[4]["purpose"] = "Prioritize test layout, test design, focused execution, and regression validation."
            steps[6]["purpose"] = "Apply test changes only after reviewing the proposed diff."
        if refactor_task:
            steps[5]["purpose"] = "Preview refactoring and confirm behavior-preserving scope before writing."

        return {
            "task": text,
            "task_type": task_type,
            "workflow": steps,
            "checkpoints": [
                "Do not implement before inspecting relevant files.",
                "Do not write before reviewing the proposed diff.",
                "Do not claim tests passed without supplied execution evidence.",
                "If a step fails, diagnose the failure before retrying.",
                "Do not repeat successful mutations; verify them with read-only tools.",
                "Finish only when acceptance criteria and verification evidence are reviewed.",
            ],
            "acceptance_criteria": [
                "Task scope and relevant files are identified.",
                "Implementation changes are reviewed before writing.",
                "Changes are read back and verified.",
                "Relevant tests are identified and test output is evaluated.",
                "Final report distinguishes completed work, test results, and unresolved issues.",
            ],
            "execution_performed": False,
        }
