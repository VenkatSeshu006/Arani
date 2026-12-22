---
name: spec-driven-development
description: Spec-Driven Development (SDD) workflow from github/spec-kit for building, automating, architecting, and designing reliable systems.
tags: [build, implement, automate, workflow, architect, design, feature, spec, plan, tasks, deep]
---

# Spec-Driven Development

Build, automate, and architect reliable software using the Spec-Kit **Specify -> Plan -> Tasks -> Implement & Verify** discipline. Ground every step in the actual codebase, keep changes minimal and coherent, and prove behavior with real verification.

## When to use
- Implementing a new feature, subsystem, API endpoint, or automation workflow.
- Architecting or refactoring multi-file changes where requirements, callers, and edge cases matter.
- Any request tagged with building, designing, or automating non-trivial behavior.

## When NOT to use
- Pure Q&A or read-only explanations that require no design or code changes.
- Tiny single-line typo or copy fixes where a full spec would be pure overhead.

## Core rules
1. **Respect repo invariants.** Follow workspace containment, approval boundaries, security defaults, and existing project helpers/conventions.
2. **Specify before coding.** Define concrete user outcomes, inputs/outputs, edge cases, and acceptance criteria upfront.
3. **Reuse before inventing.** Search the codebase for existing modules, types, and patterns before adding new abstractions.
4. **Smallest coherent plan.** Touch only the files, callers, configs, and tests required by the spec—no speculative "for later" code.
5. **Verify on the final state.** Run real tests, linters, or checks after the last edit and report only observed results.

## Workflow

### 1. Constitution & Context
- Inspect the relevant directories, entrypoints, configs, and test suites (`rg` / file reads).
- Note language/framework conventions, error-handling patterns, and security/validation boundaries.

### 2. Specify (What & Why)
- Write down the exact problem statement, inputs, outputs, invariants, and edge cases.
- Surface genuine ambiguities or conflicting requirements to the user before implementing.

### 3. Plan (How)
- Choose the simplest architecture that satisfies the spec.
- List every file, caller, schema, config, and test the change touches.
- Define the exact verification commands that will prove the implementation works.

### 4. Tasks
- Break the plan into small, dependency-ordered steps:
  1. Core data/schema/logic
  2. Wiring (API, CLI, UI, or callers)
  3. Tests and edge-case checks

### 5. Implement & Verify
- Execute each task cleanly, keeping functions small and avoiding duplicate logic.
- Run the planned test suite / build / linter after the final edit.
- Confirm all acceptance criteria pass without skipped or relaxed assertions.

## Approval & safety
- **Read-only**: codebase inspection, spec drafting, and planning require no approval.
- **Code/config writes**: stay within the active workspace; ask before destructive migrations, schema drops, or modifying shared production configs/secrets.
- **Never bypass checks**: do not weaken tests, disable linters, or mock away the behavior being verified.

## Failure handling
- **Ambiguous requirements**: stop and ask concise clarifying questions rather than guessing.
- **Failing tests or type errors**: diagnose root cause, fix in shared code (max 3 iterations per failing check), and re-run the full relevant suite.
- **Blocked environment**: if a required dependency, service, or permission is missing, report the exact blocker.

## Report format
- **Spec summary**: goal and key acceptance criteria
- **Changes**: files created/modified with brief purpose
- **Verification**: exact commands run and observed pass/fail counts
- **Open items / risks**: any untested edge cases or deferred work

## Examples

**Good**
> Inspected `api/routes.py` and `tests/test_api.py`. Specified pagination params (`limit`, `offset`, max 100). Planned changes to `routes.py` and `test_api.py`. Implemented, ran `pytest tests/test_api.py` (14 passed), and reported exact results.

**Bad (do not do this)**
> Immediately wrote 3 new abstraction classes across 6 files without checking existing helpers, skipped tests, and claimed "Feature complete".

## Quick checklist
- [ ] Existing codebase patterns and callers inspected
- [ ] Spec (inputs, outputs, edge cases, acceptance criteria) defined
- [ ] Simplest plan covering all touched callers and tests
- [ ] Dependency-ordered tasks executed
- [ ] Real tests/checks run after final edit with observed output
