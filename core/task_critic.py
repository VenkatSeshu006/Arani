"""Independent deterministic critic for planned and executed task graphs."""

from __future__ import annotations

from collections import Counter
from typing import Any


ALLOWED_ACTIONS = {
    "research", "analyze_data", "inspect", "implementation", "test", "verify",
    "write", "desktop", "vision", "web_automation", "unsupported",
    "deep_research", "deep_engineering", "writer", "agent_governance",
}


class TaskCritic:
    """Validate plan structure and execution evidence without trusting agent prose."""

    MAX_STEPS = 20

    def critique_plan(self, plan: Any) -> dict[str, Any]:
        steps = getattr(plan, "steps", None)
        if not isinstance(steps, list) or not steps:
            return self._result(False, ["Plan must contain at least one step."], {"step_count": 0})
        findings: list[str] = []
        if len(steps) > self.MAX_STEPS:
            findings.append(f"Plan exceeds the {self.MAX_STEPS}-step limit.")
        numbers = [getattr(step, "step_number", None) for step in steps]
        if any(type(number) is not int for number in numbers):
            return self._result(False, ["Step numbers must be integers."], {"step_count": len(steps)})
        if numbers != list(range(1, len(steps) + 1)):
            findings.append("Step numbers must be unique, ordered, and contiguous from one.")
        known: set[int] = set()
        for step in steps:
            number = getattr(step, "step_number", None)
            action = str(getattr(step, "action", "")).strip().lower()
            description = str(getattr(step, "description", "")).strip()
            outputs = getattr(step, "expected_outputs", []) or []
            criteria = getattr(step, "acceptance_criteria", []) or []
            deps = getattr(step, "depends_on", []) or []
            if action not in ALLOWED_ACTIONS:
                findings.append(f"Step {number} has unsupported action '{action}'.")
            if not description:
                findings.append(f"Step {number} has no description.")
            if not isinstance(outputs, list) or not all(isinstance(x, str) and x.strip() for x in outputs):
                findings.append(f"Step {number} has invalid expected_outputs.")
            if not isinstance(criteria, list) or not all(isinstance(x, str) and x.strip() for x in criteria):
                findings.append(f"Step {number} has invalid acceptance_criteria.")
            if not isinstance(deps, list) or any(type(d) is not int for d in deps):
                findings.append(f"Step {number} has invalid dependencies.")
                deps = []
            if len(deps) != len(set(deps)):
                findings.append(f"Step {number} repeats a dependency.")
            for dependency in deps:
                if dependency not in known:
                    findings.append(f"Step {number} depends on non-prior step {dependency}.")
            known.add(number)
        return self._result(not findings, findings, {"step_count": len(steps), "actions": [getattr(s, "action", "") for s in steps]})

    def critique_execution(self, plan: Any, report: dict[str, Any]) -> dict[str, Any]:
        plan_check = self.critique_plan(plan)
        if not plan_check["passed"]:
            return plan_check
        findings = []
        steps = list(getattr(plan, "steps", []) or [])
        expected = {getattr(step, "step_number", None) for step in steps}
        execution = report.get("execution") if isinstance(report, dict) else None
        verification = report.get("verification") if isinstance(report, dict) else None
        execution = execution if isinstance(execution, list) else []
        records = verification.get("records", []) if isinstance(verification, dict) else []
        records = records if isinstance(records, list) else []

        exec_steps = [row.get("step_number") for row in execution if isinstance(row, dict)]
        verify_steps = [row.get("step_number") for row in records if isinstance(row, dict)]
        if any(not isinstance(row, dict) or type(row.get("step_number")) is not int
               for row in execution + records):
            return self._result(False, ["Malformed execution or verification record."], {})
        if len(verify_steps) != len(set(verify_steps)):
            findings.append("Duplicate verification records for the same step.")
        if set(exec_steps) != expected:
            findings.append("Execution records do not cover exactly the planned steps.")
        if set(verify_steps) != expected:
            findings.append("Verification records do not cover exactly the planned steps.")

        # Retries legitimately create repeated records; only the latest attempt decides completion.
        by_execution = {row.get("step_number"): row for row in execution if isinstance(row, dict)}
        by_verification = {row.get("step_number"): row for row in records if isinstance(row, dict)}
        for step in steps:
            number = getattr(step, "step_number", None)
            record = by_execution.get(number)
            checked = by_verification.get(number)
            if record and record.get("status") != "completed":
                findings.append(f"Step {number} execution status is not completed.")
            if checked and checked.get("status") != "passed":
                findings.append(f"Step {number} verification did not pass.")
            if record and checked:
                action = getattr(step, "action", None)
                if checked.get("action") not in (None, action):
                    findings.append(f"Step {number} verification action differs from the plan.")
                if record.get("action") not in (None, action):
                    findings.append(f"Step {number} execution action differs from the plan.")

        unassigned = report.get("unassigned", []) if isinstance(report, dict) else []
        if unassigned:
            findings.append("One or more planned steps are unassigned.")
        reported_status = str(report.get("status", "")).lower() if isinstance(report, dict) else ""
        if reported_status == "completed" and findings:
            findings.insert(0, "Report claims completion despite unresolved critic findings.")
        passed = not findings and reported_status == "completed" and len(steps) == len(expected)
        return self._result(passed, findings, {
            "planned_steps": len(expected),
            "execution_steps": len(exec_steps),
            "verified_steps": len(verify_steps),
            "reported_status": reported_status,
        })

    @staticmethod
    def _result(passed: bool, findings: list[str], metrics: dict[str, Any]) -> dict[str, Any]:
        return {"passed": bool(passed), "findings": findings, "metrics": metrics}
