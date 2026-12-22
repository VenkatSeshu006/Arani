"""Arani Verifier Agent."""

import json
from typing import Any
from agents.base_agent import BaseAgent
from core.evaluation import TaskEvaluator


def _check_delivery_file(root, expected, evidence):
    """Reopen the generated file inside the workspace, independently of writer claims."""
    from tools.filesystem import AraniFilesystem
    from tools.data_analysis import WorkspaceDataTools

    fs = AraniFilesystem(root)
    reader = WorkspaceDataTools(fs)
    for item in reversed(evidence):
        if item.get("source") != "arani_tool_runtime" or item.get("status") != "success":
            continue
        if item.get("tool") not in {"create_docx_document", "create_html_report", "create_pptx_presentation"}:
            continue
        result = json.loads(item["result"])
        path = result["path"]
        if expected == ["Presentation"] and path.lower().endswith(".pptx"):
            from tools.document_design import inspect_pptx_layout
            from pptx import Presentation
            info = reader.extract_pptx_text(path)
            source = fs._resolve(path)
            if (result.get("layout_passed") and info["slide_count"] == result["slides"]
                    and not inspect_pptx_layout(source)["findings"]
                    and any(shape.has_chart for slide in Presentation(source).slides for shape in slide.shapes)):
                return path
        if expected == ["Report"]:
            if path.lower().endswith(".docx") and reader.extract_docx_text(path)["text"].strip():
                return path
            if path.lower().endswith(".html") and fs.read_file(path).strip():
                return path
    return None


class VerifierAgent(BaseAgent):
    """Agent responsible for deterministic validation and verification."""

    def __init__(self):
        super().__init__(
            name="VerifierAgent",
            description="Validates task results, reviews changes, and checks test evidence.",
            capabilities=["verification", "validation", "code_review"],
        )
        self.evaluator = TaskEvaluator()

    def run(
        self,
        task: str,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        context = context or {}

        output = context.get("output")
        execution_status = context.get("execution_status", "completed")
        evidence = context.get("evidence", [])

        if output is None:
            prior_steps = context.get("execution_results", [])
            if prior_steps and context.get("delivery"):
                checks = []
                for step in prior_steps:
                    result = step.get("output")
                    check = self.evaluator.evaluate(
                        task=step["task"], output=result, execution_status=step["status"],
                        evidence=result.get("tool_evidence", []) if isinstance(result, dict) else [],
                        action=step["action"],
                    )
                    row = {"step_number": step["step_number"], **check.to_dict()}
                    if step["action"] == "write" and check.status == "passed":
                        try:
                            row["artifact"] = _check_delivery_file(
                                context["delivery_workspace"], step["expected_outputs"], result["tool_evidence"])
                        except Exception as exc:
                            row["artifact_error"] = type(exc).__name__
                        if not row.get("artifact"):
                            row["status"] = "needs_review"
                    checks.append(row)
                status = "passed" if all(row["status"] == "passed" for row in checks) else "needs_review"
                return {"agent": self.name, "task": task, "status": status,
                        "verification": {"status": status, "checks": checks}}
            if prior_steps:
                latest = prior_steps[-1]
                output = latest.get("output")
                execution_status = latest.get("status", "failed")
                if latest.get("error"):
                    evidence = [*evidence, latest["error"]]
                if isinstance(output, dict):
                    evidence = output.get("tool_evidence", evidence)

        evaluation = self.evaluator.evaluate(
            task=task,
            output=output,
            execution_status=execution_status,
            evidence=evidence,
            action=context.get("action"),
        )

        return {
            "agent": self.name,
            "task": task,
            "status": evaluation.status,
            "verification": evaluation.to_dict(),
        }
