"""Greenfield code recipe: two-block generation + safe_write_file + run_pytest + one repair."""

from __future__ import annotations

import re
import time
from typing import Any, Callable


_SYSTEM_PROMPT = (
    "Reply with exactly two fenced python blocks: "
    "first the implementation, second the pytest tests. No other text."
)
_BLOCK_RE = re.compile(r"```python\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_TOP_DEF_RE = re.compile(r"^(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\b", re.MULTILINE)


def _snake_case(name: str) -> str:
    s1 = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"[^a-zA-Z0-9_]+", "_", s1).strip("_").lower() or "solution"


def _task_slug(task: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (task or "").lower()).strip("_")
    return (slug[:40].rstrip("_") or "greenfield_task")


def _extract_two_blocks(reply: str) -> tuple[str, str] | None:
    blocks = [b.strip() for b in _BLOCK_RE.findall(str(reply or "")) if b.strip()]
    if len(blocks) >= 2:
        return blocks[0] + "\n", blocks[1] + "\n"
    if len(blocks) == 1:
        single = blocks[0]
        # Small local models often put both implementation and tests in one ```python block.
        m = re.search(
            r"(?m)^(?:#\s*test[^\n]*\n|import\s+pytest\b|from\s+pytest\b|def\s+test_)",
            single,
            re.IGNORECASE,
        )
        if m and m.start() > 0:
            impl = single[:m.start()].strip()
            tests = single[m.start():].strip()
            if impl and tests and "def test_" in tests:
                return impl + "\n", tests + "\n"
    return None


def _module_name(code: str) -> str:
    m = _TOP_DEF_RE.search(code)
    return _snake_case(m.group(1)) if m else "solution"


def _ensure_import(tests: str, mod_name: str) -> str:
    if re.search(rf"\b(?:from\s+{re.escape(mod_name)}\s+import|import\s+{re.escape(mod_name)})\b", tests):
        return tests
    return f"from {mod_name} import *\n\n{tests}"


def run_greenfield_code_recipe(
    *,
    task: str,
    llm: Any,
    registry: Any,
    tracker: Any,
    pytest_passed_fn: Callable[[Any], bool],
    max_task_seconds: float = 240.0,
    started_at: float | None = None,
    last_tool_results: list[dict[str, Any]] | None = None,
    action_guard: Any = None,
) -> tuple[str, str] | None:
    """Execute the greenfield two-block code recipe; return (answer, status) or None to fall back."""
    t0 = started_at if started_at is not None else time.monotonic()

    def _timed_out() -> bool:
        return max_task_seconds > 0 and (time.monotonic() - t0) >= max_task_seconds

    def _chat(messages: list[dict[str, str]]) -> str:
        if hasattr(llm, "chat"):
            return str(llm.chat(messages=messages, system_prompt=_SYSTEM_PROMPT, tools=None, temperature=0.1) or "")
        prompt = "\n\n".join(f"{m['role'].upper()}:\n{m['content']}" for m in messages)
        return str(llm.generate(prompt=prompt, system_prompt=_SYSTEM_PROMPT, temperature=0.1) or "")

    if _timed_out():
        return ("Greenfield recipe stopped (incomplete): maximum task time exceeded.", "incomplete")

    messages = [{"role": "user", "content": task}]
    reply = _chat(messages)
    blocks = _extract_two_blocks(reply)
    if blocks is None:
        if _timed_out():
            return ("Greenfield recipe stopped (incomplete): maximum task time exceeded.", "incomplete")
        messages.append({"role": "assistant", "content": reply})
        messages.append({"role": "user", "content": "Reply with exactly two ```python blocks."})
        reply = _chat(messages)
        blocks = _extract_two_blocks(reply)
        if blocks is None:
            return None

    code, tests = blocks
    mod_name = _module_name(code)
    folder = _task_slug(task)
    code_path = f"{folder}/{mod_name}.py"
    test_path = f"{folder}/test_{mod_name}.py"

    def _write_pair(impl: str, test_src: str) -> None:
        fixed_tests = _ensure_import(test_src, mod_name)
        for path, content in ((code_path, impl), (test_path, fixed_tests)):
            args = {"relative_path": path, "content": content}
            res = registry.execute("safe_write_file", args)
            tracker.record_success("safe_write_file")
            if action_guard is not None:
                action_guard.record(action="safe_write_file", arguments=args, status="success", result=res)
            if last_tool_results is not None:
                last_tool_results.append({"tool": "safe_write_file", "status": "success", "result": res})

    _write_pair(code, tests)

    def _run_tests() -> tuple[Any, bool]:
        args = {"relative_path": folder, "test_path": f"test_{mod_name}.py"}
        try:
            res = registry.execute("run_pytest", args)
            ok = bool(pytest_passed_fn(res))
        except Exception as exc:
            res = f"{type(exc).__name__}: {exc}"
            ok = False
        if ok:
            tracker.record_success("run_pytest")
        if action_guard is not None:
            action_guard.record(
                action="run_pytest",
                arguments=args,
                status="success" if ok else "failed",
                result=res,
            )
        if last_tool_results is not None:
            last_tool_results.append({"tool": "run_pytest", "status": "success" if ok else "failed", "result": res})
        return res, ok

    pytest_res, passed = _run_tests()
    if not passed and not _timed_out():
        repair_prompt = (
            f"Task:\n{task}\n\n"
            f"Implementation ({code_path}):\n```python\n{code}```\n\n"
            f"Tests ({test_path}):\n```python\n{_ensure_import(tests, mod_name)}```\n\n"
            f"Pytest output:\n{str(pytest_res)[:1200]}\n\n"
            "Fix the code or tests and reply with the two ```python blocks again."
        )
        repaired_reply = _chat([{"role": "user", "content": repair_prompt}])
        repaired_blocks = _extract_two_blocks(repaired_reply)
        if repaired_blocks is not None:
            code, tests = repaired_blocks
            _write_pair(code, tests)
            pytest_res, passed = _run_tests()

    status = "completed" if passed else "incomplete"
    answer = (
        f"Files written: {code_path}, {test_path}\n"
        f"Pytest ({status}):\n{str(pytest_res)[:1200]}"
    )
    return (answer, status)
