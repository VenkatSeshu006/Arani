---
name: workflow-automation
description: Plan recurring reminders, scheduled tasks and workflow automation.
tags: [schedule, scheduled, reminder, reminders, recurring, cron, automation]
---

# Workflow Automation

Design, schedule, and verify recurring reminders, cron jobs, and automated workflows. Resolve timing, timezone, recurrence, and delivery destination upfront, prevent duplicate jobs, and confirm the saved schedule before reporting it active.

## When to use
- Creating a recurring reminder, periodic report, or cron-based background automation.
- Setting a one-shot delayed timer or auditing/updating existing scheduled jobs.

## When NOT to use
- Immediate one-time tasks that should execute right now rather than on a schedule.
- Writing one-off shell `sleep` loops in place of a real scheduler.

## Core rules
1. **Resolve all schedule parameters first.** Confirm exact trigger time, recurrence (`CronExpression` or `DurationSeconds`), timezone, prompt/payload, and destination.
2. **Check for duplicates.** List existing active schedules/tasks (`manage_task` `list` or the target scheduler's list command) before creating a new one to avoid duplicate notifications.
3. **Never use shell `sleep` as a timer.** Use the platform's scheduling tool (`schedule`) or OS/service scheduler.
4. **Gate persistent or external automations.** Confirm with the user before creating daemon cron jobs (`IsDaemon: true`) or workflows that send external messages/writes automatically.
5. **Confirm the saved job.** Verify the created job ID, next run time, and recurrence expression before telling the user it is scheduled.

## Workflow

### 1. Clarify & Inspect Existing Jobs
- Extract: what action runs, how often (`cron` vs one-shot `DurationSeconds`), timezone (explicitly convert local time to UTC/system timezone if needed), and where results go.
- List active tasks/schedules (e.g., `manage_task(Action="list")`) to check for existing jobs doing the same thing.

### 2. Configure & Approve
- Translate recurrence into a valid 5-field cron expression (e.g., `0 9 * * 1-5` for 09:00 weekdays) or seconds for a one-shot timer.
- Confirm the exact schedule, timezone, and any write/external side effects with the user when creating a standing daemon job.

### 3. Create & Verify
- Call `schedule` (with `IsDaemon: true` only for standing jobs meant to persist after the current task) or the target automation tool.
- Verify the returned task/job ID and schedule parameters in tool output.

## Approval & safety
- **Read-only**: listing active schedules and validating cron expressions require no approval.
- **One-shot / local timer**: proceed when explicitly requested.
- **Standing daemon / external side effects**: require explicit user approval showing exact recurrence, timezone, and action before enabling.

## Failure handling
- **Ambiguous timezone or cadence**: ask the user to clarify (e.g., "9am in which timezone?") instead of guessing.
- **Duplicate job found**: show the existing job and ask whether to update, replace, or keep it.
- **Invalid cron / scheduler error**: fix the expression or report the exact scheduler error (max 3 attempts).

## Report format
- **Job / Task ID**: identifier of the saved schedule
- **Schedule**: cron expression or delay + resolved timezone
- **Action / Destination**: what runs and where output is delivered
- **Status**: verified active (or paused/pending approval)

## Examples

**Good**
> User: "Remind me every Monday at 9am IST to review PRs."
> Checked `manage_task(Action="list")` (no duplicate). Converted 09:00 IST to `30 3 * * 1` UTC (or system local), confirmed with user, created daemon schedule via `schedule`, and reported job ID and next trigger.

**Bad (do not do this)**
> Ran `sleep 3600` in a shell or guessed UTC instead of the user's timezone, and claimed "Scheduled!" without checking if a duplicate job already existed.

## Quick checklist
- [ ] Action, cadence, timezone, and destination resolved
- [ ] Existing schedules checked for duplicates
- [ ] No shell `sleep` workarounds used
- [ ] Standing/external automations explicitly approved
- [ ] Saved job ID and schedule verified
