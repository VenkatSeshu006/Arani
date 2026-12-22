---
name: code-maintenance
description: Diagnose and repair failing tests or existing code.
tags: [refactor, debugging, regression]
---

# Code Maintenance

Diagnose and repair failing tests, regressions, or bugs in existing code with the smallest complete, verifiable fix. Never guess at root causes or report a fix as passing without running the relevant checks after the final edit.

## When to use
- Investigating a failing unit/integration test, build error, type error, or runtime bug.
- Fixing a regression in an existing module while preserving public behavior.
- Refactoring a broken or duplicated code path directly tied to a bug.

## When NOT to use
- Greenfield feature design or full-repo rewrites when a targeted fix is sufficient.
- Speculative refactors unrelated to the reported failure.
- Modifying test assertions just to make a broken implementation pass.

## Core rules
1. **Reproduce before editing.** Run the failing test or build command first to observe the exact error and stack trace.
2. **Locate callers and root cause.** Grep all callers of the affected function/symbol so you fix the root cause once rather than patching symptoms.
3. **Smallest complete change.** Touch only the files required to fix the bug and its affected callers/tests; avoid unrelated cleanup.
4. **Preserve error handling and contracts.** Keep existing validation, types, edge-case guards, and public signatures intact unless the contract itself is broken.
5. **Verify after the final edit.** Re-run the focused tests (and related suite/typecheck) after your last edit and report exact pass/fail counts.
6. **Bounded retries.** Max 3 edit-and-test iterations per failure; if still failing, stop and reassess with the user.

## Workflow

### 1. Reproduce & Inspect
- Run the failing test or build command (e.g., `pytest <path>`, `npm test -- <file>`, `cargo test <name>`, `go test ./...`).
- Read the failing test and the implementation block around the stack trace.

### 2. Trace Callers & Root Cause
- Search for all callers/usages of the broken function or type (`rg -n` / grep).
- Identify why the failure occurs (bad assumption, edge case, type mismatch, stale caller) and check whether other callers share the same bug.

### 3. Implement Minimal Fix
- Apply the smallest clean fix in the shared code (or add a regression test if the bug lacked coverage).
- Do not weaken assertions, skip tests, or add broad try/except blocks that swallow errors.

### 4. Verify Postcondition
- Re-run the focused test(s), then run the broader relevant suite/linter/typecheck if fast and available.
- Confirm `git diff` is clean and strictly scoped.

## Approval & safety
- **Read-only (no approval needed):** Running tests, reading files, grepping callers, checking `git status` / `git diff`.
- **Write (scoped to task):** Editing source/test files to fix the reproduced bug.
- **High-impact (explicit approval first):** Database migrations, deleting data/files, changing auth/security boundaries, or modifying CI/deployment configs.

## Failure handling
- **Cannot reproduce:** Report the exact command run and observed output; ask the user for environment details, fixtures, or steps to reproduce.
- **Fix breaks other tests:** Inspect the newly failing tests to see if the fix violated an existing contract; revert or adjust within the 3-attempt limit.
- **Missing test runner / dependencies:** Report the exact missing tool or environment error rather than guessing behavior by reading code alone.

## Report format
- **Goal**: failing test or bug being fixed
- **Actions taken**: root cause found, files edited, and commands run
- **Verified state**: exact test/build commands run after the final edit and observed pass/fail counts
- **Issues / needs from you**: unverified suites, skipped tests, or remaining edge-case risks

## Examples

**Good**
> User: "Fix the failing `test_parse_duration` test."
> Run `pytest tests/test_time.py -k test_parse_duration` → reproduce `ValueError` on `"0s"` → grep callers of `parse_duration` → fix zero-value guard in `src/time_utils.py` → re-run `pytest tests/test_time.py` → `12 passed` → report root cause, diff, and exact test result.

**Bad**
> Editing `src/time_utils.py` without running `pytest`, or changing `test_parse_duration` to expect `ValueError` so the test passes.

## Quick checklist
- [ ] Failure reproduced before editing
- [ ] Callers of the modified symbol checked
- [ ] Root cause fixed with minimal, clean diff
- [ ] Test assertions preserved (not weakened)
- [ ] Focused tests re-run after the final edit and observed passing
- [ ] Retries ≤ 3
