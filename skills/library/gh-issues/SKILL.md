---
name: gh-issues
description: Triage, inspect, create, and fix GitHub issues using the gh CLI and repository workflows.
tags: [github, issues, openclaw-compat]
---

# GitHub Issues

Triage, inspect, create, comment on, and resolve GitHub issues using the `gh` CLI and local git workflows. Always confirm repository context first, gate public writes/mutations on user approval, and verify every change against GitHub.

## When to use
- Listing, filtering, searching, or inspecting GitHub issues (`gh issue list`, `gh issue view`).
- Creating, commenting on, labeling, assigning, or closing GitHub issues.
- Investigating and fixing a bug described in a GitHub issue, then linking a PR or fix commit.

## When NOT to use
- Pull request reviews, CI/Actions debugging, or release management unrelated to issues (use `github`).
- Non-GitHub issue trackers (Jira, Linear, GitLab).

## Core rules
1. **Verify `gh` auth and repo context.** Run `gh auth status` and confirm the target `owner/repo` before reading or mutating issues.
2. **Read before write.** Always inspect the issue body, comments, and labels (`gh issue view <num>`) before commenting, editing, or implementing a fix.
3. **Gate public mutations.** Creating issues, posting comments, changing labels/assignees, or closing/reopening issues are visible to collaborators/public; get explicit approval with the exact text/fields first.
4. **Never leak secrets or internal data.** Do not paste tokens, private keys, or unrelated local paths into public GitHub issues or comments.
5. **Verify fixes with tests.** When fixing an issue in code, run the relevant test suite after your edit before claiming the issue is resolved.
6. **Bounded retries.** Max 3 attempts on transient network or API errors, then stop and report.

## Workflow

### 1. Verify Prerequisites & Repo
- Check CLI & auth: `gh auth status`
- Confirm target repo (from current git remote or explicit `-R owner/repo`): `gh repo view --json nameWithOwner`

### 2. Inspect & Triage (Read-only)
- List/filter issues:
  - `gh issue list --state open --limit 20`
  - `gh issue list --label bug --assignee @me`
- Inspect a specific issue and its comments:
  - `gh issue view <number> --comments`

### 3. Execute Approved Issue Mutations
- Present exact title, body, labels, or comment text to the user and wait for approval.
- Execute the approved command:
  - Create: `gh issue create --title "..." --body "..." --label "..."`
  - Comment: `gh issue comment <number> --body "..."`
  - Close: `gh issue close <number> --comment "..."`

### 4. Fix Issue in Code (if requested)
- Reproduce the issue locally and locate the root cause in the repo.
- Implement the minimal fix and run the relevant tests.
- If opening a PR, reference `Fixes #<number>` in the PR body (gated on user approval).

### 5. Verify Postcondition
- After any `gh issue` write, run `gh issue view <number>` (or check the returned URL) to confirm the state, labels, or comment landed as intended.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `gh auth status`, `gh issue list`, `gh issue view` | No approval needed |
| Local code edit | Fixing code on a local branch and running tests | Standard workspace rules |
| Public/remote write | `gh issue create`, `comment`, `edit`, `close`, `reopen` | Explicit user approval with exact text/target |

- If `gh` is not authenticated or lacks permissions, tell the user to run `gh auth login`; never ask them to paste a GitHub PAT into chat.

## Failure handling
- **Missing `gh` CLI**: Report that `gh` is not installed and stop.
- **Auth / 401 / 403 / SSO required**: Report the exact repo/scope error and ask the user to run `gh auth login` or authorize SSO.
- **Rate limit / network timeout**: Retry up to 3 times; if still failing, report and stop.
- **Ambiguous repo**: If no git remote exists or multiple remotes exist, ask the user for `owner/repo` rather than guessing.

## Report format
- **Repository**: `owner/repo`
- **Issue(s)**: `#number` + title + URL
- **Actions taken**: commands run and results
- **Verified state**: current issue state/labels/comments or test results observed
- **Next / pending**: any approvals needed or blocked items

## Examples

**Good**
> User: "Check open bug issues in this repo and close #42 as fixed."
> Runs `gh auth status` → `gh issue list --label bug --state open` → `gh issue view 42 --comments` → shows user the proposed close comment and asks approval → user approves → runs `gh issue close 42 --comment "Fixed in ..."` → runs `gh issue view 42` to confirm `STATE: CLOSED`.

**Bad**
> Closes #42 without reading its comments or asking the user, or posts local stack traces containing environment secrets to a public issue.

## Quick checklist
- [ ] `gh auth status` and `owner/repo` verified
- [ ] Issue read via `gh issue view` before mutating
- [ ] Explicit approval obtained for any create/comment/edit/close
- [ ] No secrets or private tokens in issue text
- [ ] Post-action state verified via `gh issue view`
- [ ] Retry count <= 3
