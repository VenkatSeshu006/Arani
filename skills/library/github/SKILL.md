---
name: github
description: Interact with GitHub repositories, pull requests, workflows, and releases via the gh CLI.
tags: [github, cli, openclaw-compat]
---

# GitHub

Inspect and manage GitHub repositories, pull requests, GitHub Actions workflow runs, and releases using the `gh` CLI (`gh pr`, `gh run`, `gh release`, `gh api`). Read-only inspection runs freely; remote writes, merges, and releases require explicit approval.

## When to use
- Checking PR status, diffs, reviews, or CI check results (`gh pr view`, `gh pr checks`, `gh run view`).
- Creating, commenting on, approving, or merging pull requests, or triggering/rerunning Actions workflows.
- Inspecting or publishing GitHub releases (`gh release list`, `gh release create`).

## When NOT to use
- Issue triage, commenting, or closing issues specifically (use `gh-issues`).
- Pure local git operations (branching, staging, committing) that do not interact with GitHub's API.

## Core rules
1. **Verify `gh` auth and repo context.** Run `gh auth status` and confirm `owner/repo` before any read or write.
2. **Read before write.** Inspect PR diffs, checks, or workflow logs before commenting, approving, merging, or rerunning.
3. **Gate all remote mutations.** Creating PRs, posting reviews/comments, merging, deleting branches, triggering workflows, or publishing releases require explicit user approval with exact parameters.
4. **Never force-merge or bypass checks.** Do not pass `--admin` or bypass branch protections unless the user explicitly instructs it and understands the risk.
5. **Protect secrets.** Never echo tokens, workflow secrets, or private env values into PR descriptions or comments.
6. **Bounded retries.** Max 3 attempts on transient network or API errors, then stop and report.

## Workflow

### 1. Verify Prerequisites & Repo
- Check auth: `gh auth status`
- Confirm target repository: `gh repo view --json nameWithOwner,defaultBranchRef`

### 2. Inspect State (Read-only)
- **Pull requests**:
  - `gh pr list --state open --limit 20`
  - `gh pr view <num> --comments`
  - `gh pr checks <num>`
- **Actions / CI**:
  - `gh run list --limit 10`
  - `gh run view <run-id> --log-failed`
- **Releases**:
  - `gh release list --limit 10`

### 3. Execute Approved Mutations
- Present the exact action (target repo, PR/branch/tag, title, body, merge strategy) and wait for explicit approval.
- Execute:
  - Create PR: `gh pr create --title "..." --body "..." --base main`
  - Merge PR: `gh pr merge <num> --squash` (or `--merge` / `--rebase` as approved)
  - Rerun failed jobs: `gh run rerun <run-id> --failed`

### 4. Verify Postcondition
- Re-query the mutated object (`gh pr view <num>`, `gh run view <run-id>`, or `gh release view <tag>`) to confirm the new state on GitHub.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `gh auth status`, `gh pr view`, `gh pr checks`, `gh run view --log-failed` | No approval needed |
| Remote write | `gh pr create`, `gh pr comment`, `gh run rerun` | Explicit user approval with exact title/body/target |
| High-impact / destructive | `gh pr merge`, `gh release create/delete`, `gh repo delete`, `--admin` | Explicit user approval for that exact irreversible action |

- For `gh api`, prefer `GET` for inspection; any `POST`/`PATCH`/`DELETE` endpoint follows the same write/destructive gates.

## Failure handling
- **Missing `gh` CLI**: Report that `gh` is not installed and stop.
- **Auth / 401 / 403 / SAML SSO**: Report the exact permission/SSO error and ask the user to run `gh auth login` or refresh SSO; never request raw PATs in chat.
- **CI log too large**: Use `--log-failed` instead of `--log` to isolate failing steps without flooding context.
- **Network / rate limit**: Retry up to 3 times; if still failing, report and stop.

## Report format
- **Repository**: `owner/repo`
- **Target**: PR `#num`, run ID, or release tag + URL
- **Actions taken**: exact `gh` commands run
- **Verified state**: observed PR state, check summary, or release status
- **Issues / needs**: pending approvals, failing checks, or auth blocks

## Examples

**Good**
> User: "Why did CI fail on PR #18?"
> Runs `gh auth status` → `gh pr checks 18` → sees failing workflow run `987654` → runs `gh run view 987654 --log-failed` → identifies failing unit test `test_token_expiry` in `auth.test.ts` → reports exact failing step and error output.

**Bad**
> Runs `gh pr merge 18 --admin` without checking CI status or asking the user, or claims a PR was created without verifying `gh pr create` exit code and URL.

## Quick checklist
- [ ] `gh auth status` and `owner/repo` verified
- [ ] Target PR/run/release inspected before mutating
- [ ] Explicit approval obtained for create/comment/merge/release/rerun
- [ ] Failing logs scoped with `--log-failed`
- [ ] Post-action state verified via `gh` read command
- [ ] Retry count <= 3
