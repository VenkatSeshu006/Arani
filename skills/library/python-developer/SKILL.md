---
name: python-developer
description: Develop, debug, test, refactor, and maintain Python applications using
  clean code and reliable engineering practices.
tags:
- python
- programming
- debugging
- testing
- refactoring
usage_count: 534
last_used_at: '2026-12-21T13:46:58.067344+05:30'
---
# Python Developer

Develop, debug, test, and refactor Python code with clean, modular engineering practices. Ground every change in observed code and actual test/linter output—never assume behavior or claim unrun tests passed.

## When to use
- Implementing new Python modules, functions, CLI tools, or API endpoints.
- Debugging runtime errors, refactoring existing Python code, or writing/fixing `pytest`/`unittest` suites.

## When NOT to use
- Live DAP breakpoint attachment (use `python-debugpy`).
- Pure documentation or non-Python tasks.

## Core rules
1. **Inspect before editing.** Read the target files, callers, `pyproject.toml`/`requirements.txt`, and existing tests before writing code.
2. **Follow repo conventions.** Match the project's Python version, typing style, formatter/linter (`ruff`, `black`, `mypy`), and error-handling patterns.
3. **Keep changes minimal and cohesive.** Avoid unnecessary dependencies, speculative abstractions, or unrelated edits to untouched files.
4. **Fix root causes.** Reproduce bugs first, trace all callers, and fix the shared cause cleanly.
5. **Preserve safety and validation.** Keep input validation, exception handling, and resource cleanup (`with` context managers) intact.
6. **Verify after final edit.** Run syntax checks, relevant tests (`pytest`), and linters after your last edit—never report tests as passing unless observed.

## Workflow

### 1. Understand Structure & Environment
- Check project layout, active virtual environment (`.venv`, `uv`, `poetry`), `pyproject.toml`, and existing test suite.
- Locate relevant symbols and callers before designing changes.

### 2. Implement & Test
- Write clean, well-typed Python with concise docstrings on new public functions/classes.
- Add or update deterministic unit tests (mocking external network/API/expensive inference calls where appropriate).
- Make edits in logical batches and keep diffs focused on the task.

### 3. Verify Postcondition
- Run `python -m py_compile` (or `ruff check`) and `pytest <target_tests>` after the final edit.
- Inspect actual stdout/stderr and exit codes; diagnose any failure from the real traceback (max 3 fix-and-retest iterations).

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Search code, read files, run read-only tests/linters | No approval needed |
| Code & test edit | Edit project `.py` files and unit tests | Follow workspace editing rules |
| High-impact | Install/upgrade dependencies, run DB migrations, delete modules, touch secrets | Explicit user approval every time |

- Never hardcode secrets, API keys, or unsafe `eval`/`shell=True` calls on untrusted input.

## Failure handling
- **Test/lint failure**: Read the exact traceback, fix the underlying issue, and re-run (max 3 attempts); if still failing, report the exact error.
- **Missing dependency or wrong venv**: Report the missing package and active interpreter; ask before installing.
- **Flaky or network-dependent test**: Isolate with deterministic mocks or state explicitly what could not be tested offline.

## Report format
- **Goal**: what was requested
- **Changes made**: modified/created files and key behavior changes
- **Verified state**: exact commands run (`pytest`, `ruff`, `py_compile`), pass/fail counts, and exit codes
- **Issues / needs from you**: skipped checks, environment gaps, or pending approvals

## Examples

**Good**
> User: "Fix `parse_duration` returning negative values on `0s` and add a test."
> Read `utils/time.py` and `tests/test_time.py` -> fix boundary check in `parse_duration` -> add `test_parse_duration_zero` -> run `pytest tests/test_time.py -q` (4 passed, exit 0) -> report file paths and observed test result.

**Bad**
> Refactoring unrelated modules, adding a third-party duration library, or reporting "All tests pass" without running `pytest`.

## Quick checklist
- [ ] Existing files, callers, and `pyproject.toml` inspected
- [ ] Changes scoped, typed, and aligned with repo conventions
- [ ] Deterministic tests added/updated for non-trivial logic
- [ ] Tests and checks executed after final edit (exit code verified)
- [ ] Retry count <= 3
