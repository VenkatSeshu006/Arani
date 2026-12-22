"""Pure-code finish-gate rules for `submit_result`."""

from __future__ import annotations

from typing import Any, Iterable

from core.verification.ledger import FactLedger
from core.verification.types import CheckResult, Problem


MAX_SUMMARY_CHARS = 4000
MAX_CLAIMS = 50


def check_result(
    ledger: FactLedger,
    summary: str,
    claims: list[dict[str, Any]],
    open_questions: list[str] | None = None,
    *,
    required_items: Iterable[str] = (),
    plan: Any = None,
    execution_report: dict[str, Any] | None = None,
    max_summary_chars: int = MAX_SUMMARY_CHARS,
    max_claims: int = MAX_CLAIMS,
) -> CheckResult:
    """Validate a `submit_result` payload using deterministic code rules only."""
    problems: list[Problem] = []
    clean_summary = str(summary or "").strip()
    if not clean_summary:
        problems.append(Problem("empty_summary", "Summary must not be empty."))
    elif len(clean_summary) > max_summary_chars:
        problems.append(Problem("summary_too_long", f"Summary exceeds {max_summary_chars} characters."))

    if not isinstance(claims, list) or not all(isinstance(c, dict) for c in claims):
        problems.append(Problem("invalid_claims", "claims must be a list of objects."))
        return CheckResult(ok=False, problems=problems)
    if not claims:
        problems.append(Problem("no_claims", "At least one claim is required."))
    if len(claims) > max_claims:
        problems.append(Problem("too_many_claims", f"claims exceeds maximum of {max_claims}."))

    open_qs = [str(q).strip() for q in (open_questions or []) if str(q).strip()]
    if open_qs:
        problems.append(Problem("open_questions", f"{len(open_qs)} open question(s) remain; resolve or call request_input."))

    addressed_items: dict[str, bool] = {}
    for idx, claim in enumerate(claims, start=1):
        text = str(claim.get("text") or "").strip()
        if not text:
            problems.append(Problem("empty_claim", f"Claim {idx} text must not be empty."))
        escalate = bool(claim.get("escalate"))
        reason = str(claim.get("reason") or "").strip()
        raw_fact_ids = claim.get("fact_ids")
        fact_ids = [str(fid).strip() for fid in raw_fact_ids if str(fid).strip()] if isinstance(raw_fact_ids, list) else []
        if raw_fact_ids is not None and not isinstance(raw_fact_ids, list):
            problems.append(Problem("invalid_fact_ids", f"Claim {idx} fact_ids must be a list."))

        has_valid_fact = False
        for fid in fact_ids:
            fact = ledger.get(fid)
            if fact is None:
                problems.append(Problem("unknown_fact_id", f"Claim {idx} cites unknown fact_id {fid!r}."))
                continue
            if fact.confidential:
                problems.append(Problem("confidential_fact", f"Claim {idx} cites confidential fact {fid}."))
                continue
            has_valid_fact = True

        if not fact_ids and not escalate:
            problems.append(Problem("uncited_claim", f"Claim {idx} must cite at least one fact_id or set escalate=true with a reason."))
        elif escalate and not reason:
            problems.append(Problem("missing_escalation_reason", f"Claim {idx} sets escalate=true without a reason."))

        item_key = str(claim.get("item") or "").strip()
        if item_key:
            addressed_items[item_key] = addressed_items.get(item_key, False) or has_valid_fact or (escalate and bool(reason))

    req_list = [str(r).strip() for r in required_items if str(r).strip()]
    if req_list and not all(addressed_items.get(req, False) for req in req_list):
        # Never leak hidden checklist names or counts verbatim to the model.
        problems.append(
            Problem("missing_required_item", "One or more required review items are not yet addressed with a verified fact or escalation.")
        )

    if plan is not None and execution_report is not None:
        from core.task_critic import TaskCritic

        critique = TaskCritic().critique_execution(plan, execution_report)
        if not critique.get("passed"):
            for finding in critique.get("findings") or ["Execution critic failed."]:
                problems.append(Problem("orchestrator_critic_failed", str(finding)))

    return CheckResult(ok=not problems, problems=problems)


def result_problem(result, *, _depth=0):
    """A negative signal overrides a positive status, including nested verification."""
    if not isinstance(result, dict):
        return "operation returned false" if result is False else None
    status = str(result.get("status", "")).strip().lower()
    if status in {"planning_failed", "paused", "failed", "error", "blocked", "denied", "cancelled", "incomplete",
                  "partial", "needs_review", "awaiting_approval", "unsupported", "timed_out"}:
        return status
    for field in ("success", "ok", "verified", "layout_passed"):
        if result.get(field) is False:
            return f"{field} is false"
    for field in ("returncode", "exit_code"):
        if result.get(field, 0) != 0:
            return f"{field} is nonzero"
    if _depth >= 8:
        return "verification nesting limit reached"
    nested = result.get("result")
    if nested is False or isinstance(nested, dict):
        if problem := result_problem(nested, _depth=_depth + 1):
            return f"nested result: {problem}"
    summary = result.get("summary")
    if isinstance(summary, dict):
        if summary.get("failed_steps") or summary.get("unassigned_steps"):
            return "unresolved plan steps"
        if ("total_steps" in summary and "completed_steps" in summary
                and summary["completed_steps"] != summary["total_steps"]):
            return "incomplete plan"
    for group in ("execution", "checks"):
        rows = result.get(group)
        if isinstance(rows, list):
            for index, row in enumerate(rows, 1):
                if isinstance(row, dict):
                    if row.get("passed") is False or row.get("status") in ("pending", "running", "skipped"):
                        return f"{group} item {index} did not pass"
                    for part in (row, row.get("output")):
                        if problem := result_problem(part, _depth=_depth + 1):
                            return f"{group} item {index}: {problem}"
    for key in ("verification", "visual_review", "validation"):
        check = result.get(key)
        if check is False:
            return f"{key} did not pass"
        if isinstance(check, dict):
            if (_depth >= 8 or check.get("passed") is False
                    or check.get("status") not in (None, "completed", "success", "passed", "ok")
                    or result_problem(check, _depth=_depth + 1)):
                return f"independent {key} did not pass"
    return None


def required_actions(task, lane):
    """Predeclare tool evidence for explicit deliverables before a model can claim completion."""
    import re
    text = task.strip().lower()
    if re.search(r"\b(?:never|without|do not|don't|only explain|how to)\b", text):
        return {}
    if lane == "documents" and re.match(r"^(?:(?:please|can you|could you) )*(?:make|create|generate|build|prepare|write|save|export)\b", text):
        formats = [
            ("presentation", r"\b(?:pptx?|powerpoint|presentation|slides|deck)\b", "create_pptx_presentation"),
            ("spreadsheet", r"\b(?:xlsx|excel workbook|spreadsheet)\b", "create_xlsx_workbook"),
            ("Word document", r"\b(?:docx|word document)\b", "create_docx_document"),
        ]
        output = re.split(r"\b(?:from|using|based on|about)\b", text, maxsplit=1)[0]
        return {label: {tool} for label, pattern, tool in formats if re.search(pattern, output)}
    if lane == "analysis" and re.match(r"^(?:please )?(?:analy[sz]e|inspect|summari[sz]e|profile)\b", text):
        return {ext + " analysis": {"analyze_" + ext, "execute_workspace_python"}
                for ext in ("csv", "xlsx", "json") if re.search(r"\." + ext + r"\b", text)}
    if lane == "research" and re.match(r"^(?:please )?(?:research|search the web|find recent)\b", text):
        return {"retrieved sources": {"fetch_webpage", "web_search", "search_news", "research_topic_ai"}}
    return {}
