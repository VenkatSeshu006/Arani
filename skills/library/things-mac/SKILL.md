---
name: things-mac
description: Read, search, and manage Things 3 tasks, projects, and areas on macOS via things CLI.
tags: [things3, macos, openclaw-compat]
---

# Things Mac

Inspect and manage Things 3 to-dos, projects, areas, and inbox items on macOS using the `things` CLI (`things-cli`) or `things:///` URL schemes. Check the host OS first, read before mutating, and verify every created or updated task.

## When to use
- Listing or searching Things 3 Inbox, Today, Upcoming, Anytime, Projects, or Areas on macOS.
- Creating, updating, tagging, scheduling, or completing Things 3 to-dos when requested.

## When NOT to use
- Running on Windows or Linux (Things 3 and `things-cli` are macOS-only).
- Managing Trello boards or generic workspace files (use `trello` or `workspace-organizer`).

## Core rules
1. **macOS only.** Verify the host OS is `Darwin` (macOS) before running any Things command; stop immediately on non-macOS hosts.
2. **Verify CLI and database access.** Confirm `things` (`things-cli`) is installed and has permission to read Things 3 data.
3. **Read before writing.** Search or list existing tasks/projects before creating or modifying items to avoid duplicates or wrong IDs.
4. **Gate destructive actions.** Never delete, trash, or bulk-complete tasks without explicit user approval.
5. **Verify post-action state.** Re-query the affected list or task ID to confirm the change landed.

## Workflow

### 1. Platform & CLI Check
- Confirm OS is macOS (`uname -s` == `Darwin`) and Things 3 is installed.
- Check `things --help` (or `which things`) to confirm `things-cli` is available.

### 2. Read / Search (Read-only)
- Run read commands such as `things inbox`, `things today`, `things upcoming`, `things projects`, or `things search "<query>"` per `things --help`.
- Note exact task titles, UUIDs, and target project/area names.

### 3. Write / Update (When Requested)
- Create or update tasks via `things` CLI or `open "things:///add?..."` / `things:///update?...` (URL-encoded parameters; requires auth token for `update` URLs).
- Re-query the target list (`things inbox` / `things today` / `things search`) to confirm the task appears with the expected title, date, and tags.

## Approval & safety
- **Read-only**: listing Today, Inbox, Upcoming, Projects, Areas, or searching tasks requires no approval.
- **Create / update**: proceed when explicitly requested with clear title/target; confirm if ambiguous.
- **Delete / bulk-complete / bulk-reschedule**: always require explicit user approval before executing.
- **Privacy**: Things tasks may contain personal or sensitive reminders; only quote what is needed for the task.

## Failure handling
- **Non-macOS host**: state clearly that `things-mac` requires macOS and Things 3, and stop.
- **CLI missing**: report that `things` (`things-cli`) is not installed.
- **Permission denied (Full Disk Access / Automation)**: instruct the user to grant terminal access in macOS System Settings rather than trying to bypass it.

## Report format
- **Host & tool**: macOS + `things` CLI confirmed
- **Action**: read query or write operation performed
- **Verified result**: matching tasks, counts, or confirmed created/updated task details
- **Issues**: OS mismatch, missing CLI, or permission blocks

## Examples

**Good**
> Confirmed macOS (`Darwin`) and `things` CLI. Ran `things today` (3 tasks found). User asked to add `"Review Q4 budget"` to Today; executed add and verified via `things today` (now 4 tasks, `"Review Q4 budget"` present).

**Bad (do not do this)**
> Ran `things today` on a Windows machine or reported a task as added without checking `things` output.

## Quick checklist
- [ ] Host verified as macOS (`Darwin`)
- [ ] `things` CLI verified
- [ ] Existing tasks/projects checked before mutating
- [ ] Destructive/bulk actions explicitly approved
- [ ] Post-action state verified via read query
