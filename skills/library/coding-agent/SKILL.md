---
name: coding-agent
description: Delegate complex coding tasks to local coding agent CLIs such as Codex, Claude Code, or OpenCode.
tags: [coding, automation, openclaw-compat]
---

# Coding Agent

Delegate complex or multi-file coding tasks to external local coding agent CLIs (`codex`, `claude`, `opencode`, `pi`) in an explicit, scoped workspace directory with clear acceptance criteria and non-interactive flags.

## When to use
- The user explicitly asks to run Codex, Claude Code, OpenCode, or another local coding agent CLI.
- Delegating a self-contained implementation, refactor, or code-generation task where the external agent CLI is installed and authenticated.

## When NOT to use
- Simple 1–2 file edits or quick lookups you can complete directly and faster with local file/command tools.
- Unauthenticated environments where the target CLI has no API key or login session.
- Running an external agent with unrestricted write/auto-approve flags in an unbacked or production directory without user approval.

## Core rules
1. **Verify CLI and auth first.** Confirm the target binary (`codex`, `claude`, `opencode`, `pi`) is installed and authenticated before delegating.
2. **Scope the working directory.** Always run inside an explicit project/workspace path (prefer a clean git working tree or worktree so diffs are reviewable).
3. **Write a crisp, bounded prompt.** State the exact goal, target files/constraints, and verification command the delegated agent must run.
4. **Gate autonomous/write modes.** Never enable full-auto or unrestricted execution flags without explicit user approval.
5. **Verify the delegated result independently.** Inspect `git status` / `git diff` and run tests yourself after the delegated CLI finishes—never trust its summary blindly.
6. **Bounded retries.** Max 3 attempts; if the delegated CLI hangs, errors on auth, or loops, stop and report.

## Workflow

### 1. Check Prerequisites & Workspace
- Verify the requested CLI exists (`command -v codex` / `claude` / `opencode`) and check its help/non-interactive flags (`--help`).
- Check `git status` in the target workspace so you can separate pre-existing changes from the delegated agent's edits.

### 2. Construct & Approve Delegation
- Draft the prompt with: target directory, specific task, constraints (no unrelated edits), and required test/build check.
- Confirm with the user if the command will modify files or use autonomous execution flags.

### 3. Run & Monitor
- Execute the CLI in the target directory with explicit non-interactive/scoped flags and a reasonable timeout.
- Capture stdout/stderr without printing any environment secrets.

### 4. Verify Postcondition
- Run `git diff --stat` (and inspect key diffs) to verify only expected files changed.
- Run the project's test/build command independently to confirm the code actually compiles and passes.

## Approval & safety
- **Read-only (no approval needed):** Checking CLI version/help, `git status`, running read-only analysis prompts.
- **Write (explicit approval):** Launching a coding agent that edits workspace files or runs shell commands.
- **High-impact (explicit approval every time):** Running with `--full-auto` / `--dangerously-skip-permissions`-style flags, or targeting a directory without version control.

## Failure handling
- **CLI not installed:** Report the missing binary and offer to perform the coding task directly using local tools.
- **Auth / quota error:** Stop immediately and ask the user to authenticate the CLI (`codex login`, `claude login`, or API key env var); do not retry in a loop.
- **Timeout or partial edits:** Show `git status` and `git diff --stat` of any partial changes so the user can decide whether to keep, revert, or resume.

## Report format
- **Goal**: delegated coding task
- **Actions taken**: CLI command run, workspace path, and files modified
- **Verified state**: independent `git diff --stat` and test/build verification results
- **Issues / needs from you**: auth errors, partial changes, or pending review

## Examples

**Good**
> User: "Have Codex add unit tests for `src/parser.py`."
> Verify `codex --version` and clean `git status` → user approves write run → run `codex` scoped to `src/parser.py` and `tests/test_parser.py` → inspect `git diff` → run `pytest tests/test_parser.py` independently → report `8 passed` and changed files.

**Bad**
> Launching `claude` with unrestricted auto-approve flags in `C:\` or reporting "Done!" based only on the sub-CLI's text output without checking `git diff` or running tests.

## Quick checklist
- [ ] Target coding CLI binary and auth verified
- [ ] Explicit workspace directory and `git status` checked
- [ ] User approved write/autonomous flags
- [ ] Independent `git diff` and test/build run completed after delegation
- [ ] Retries ≤ 3
