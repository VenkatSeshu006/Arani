"""Ordered tasks with durable checkpoints for completed steps."""
import re


_SAVE = re.compile(
    r"save (?:it|(?:the )?(?:results?|answer|findings|report)) (?:as|to) "
    r"(?P<path>(?:[a-z0-9_-]+/)*[a-z0-9_-]+\.(?:md|txt))\.?", re.I | re.ASCII)


def report_path(instruction):
    match = _SAVE.fullmatch(instruction)
    return match["path"] if match else None


def _report_plan(prompt):
    # ponytail: only infer a single report handoff. Use numbered workflows for longer plans.
    if re.search(r"""[\r\n"'~\x60;]|(?:\b(?:if|unless|without|not|never|only|before|instead|except|after|don’t)\b)""", prompt, re.I):
        return []
    parts = re.split(r",?\s+(?:and\s+)?then\s+", prompt.strip(), flags=re.I)
    if len(parts) != 2 or not report_path(parts[1]):
        return []
    request = re.sub(r"^(?:please\s+)?(?:first[ ,]+)?", "", parts[0], flags=re.I).strip()
    if not re.match(r"^(?:research|compare|calculate|compute|analy[sz]e|find)\s+\S", request, re.I):
        return []
    if re.search(r"\b(?:delete|remove|send|email|publish|post|deploy|install|execute|save|upload|write|schedule|run)\b", request, re.I):
        return []
    if not re.match(r"^(research|compare)\b", request, re.I):
        from core.verified_tasks import series_request
        if not series_request(request):
            return []
    return [request, parts[1]]


def steps_for(prompt):
    lines = [line.strip() for line in prompt.strip().splitlines() if line.strip()]
    if not lines or lines[0].casefold() not in {"workflow:", "execute steps:", "run these steps:"}:
        return _report_plan(prompt)
    if not 2 <= len(lines) - 1 <= 20:
        raise ValueError("Use 2 to 20 numbered steps, one per line.")
    steps = []
    for number, line in enumerate(lines[1:], 1):
        match = re.fullmatch(rf"(?:step\s+)?{number}[.):]\s+(.+)", line, re.I)
        if not match:
            raise ValueError(f"Expected step {number}. Use one instruction per numbered line.")
        steps.append(match[1])
    return steps


def checkpoint(events, total):
    answers = []
    pending = None
    for event in events:
        if event.type == "plan_step_started":
            number = event.data.get("step")
            if type(number) is not int or number != len(answers) + 1 or number > total:
                raise ValueError("Invalid workflow step. Review task history.")
            pending = number
        elif event.type == "plan_step_completed":
            number = event.data.get("step")
            if type(number) is not int or number != pending or number != len(answers) + 1 or number > total:
                raise ValueError("Out-of-order workflow checkpoint. Review task history.")
            answers.append(str(event.data["answer"]))
            pending = None
    return answers, pending


def _report_body(request, answer, result):
    """Validate the handoff once, before checkpointing it for publication."""
    from core.verified_tasks import series_request
    research = re.match(r"^(?:research|compare)\b", request, re.I)
    series = None if research else series_request(request)
    evidence = {"fetch_webpage"} if research else {"analyze_csv", "analyze_json", "analyze_xlsx", "run_pytest"}
    if series:
        evidence = {series[0]}
    raw = result.get("result")
    calls = raw.get("tool_calls", []) if isinstance(raw, dict) else []
    if not any(c.get("status") == "success" and c.get("tool") in evidence for c in calls):
        return None
    if not series:
        return answer
    tool, args = series
    values = args["values"]
    if tool == "describe_numbers":
        low, high = min(values), max(values)
        summary = (f"The {len(values)} observations range from {low:.10g} to {high:.10g}, "
                   f"a spread of {high - low:.10g}.")
        answer = "\n".join("- " + line for line in answer.splitlines())
    else:
        summary = f"The fit assumes {len(values)} equally spaced observations in the supplied order."
    return f"{summary}\n\n{answer}"


def execute_steps(steps, run, record, cancelled, previous=(), *, publish=None):
    answers = list(previous)
    status = "completed"
    reason = ""
    for index in range(len(answers), len(steps)):
        if cancelled():
            status = "cancelled"
            break
        number = index + 1
        record({"type": "plan_step_started", "step": number, "total": len(steps)})
        path = report_path(steps[index])
        if path:
            if not answers or not publish:
                result = {"status": "needs_review", "answer": "No previous result or approved report writer."}
            else:
                result = publish(path, answers[-1])
        else:
            result = run(steps[index], number)
        from core.verification import result_problem
        if result.get("status") == "completed" and (problem := result_problem(result)):
            result = {**result, "status": "needs_review", "answer": f"Step {number} failed verification. {problem}."}
        answer = str(result.get("answer") or "").strip()
        if result.get("status") == "completed":
            if result.get("intent") == "CLARIFY" or not answer:
                result = {"status": "needs_review", "answer": answer or "No result was returned."}
            elif index + 1 < len(steps) and report_path(steps[index + 1]):
                answer = _report_body(steps[index], answer, result)
                if not answer:
                    result = {"status": "needs_review", "answer": "Missing source, calculation or test evidence for the report."}
        if result.get("status") != "completed":
            status = "cancelled" if cancelled() else "needs_review"
            reason = str(result.get("answer") or result.get("status") or "No result")[:500]
            record({"type": "plan_step_stopped", "step": number, "status": result.get("status"), "reason": reason})
            break
        record({"type": "plan_step_completed", "step": number, "answer": answer})
        answers.append(answer)
    summary = [f"{i}. {answer}" for i, answer in enumerate(answers, 1)]
    if len(answers) < len(steps):
        if reason:
            summary.append(reason)
        summary.append(f"Stopped at step {len(answers)+1}. Review its effects before resuming.")
    summary = "\n".join(summary)
    return {"status": status, "intent": "TASK", "answer": summary,
            "result": {"status": status, "answer": summary, "completed": len(answers), "total": len(steps), "answers": answers, "reason": reason}}
