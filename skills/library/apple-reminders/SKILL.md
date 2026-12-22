---
name: apple-reminders
description: List, add, complete, and manage Apple Reminders using the remindctl CLI or macOS automation.
tags: [reminders, macos, openclaw-compat]
---

# Apple Reminders

Inspect reminder lists, add reminders with due dates or priorities, and mark items complete using `remindctl`, `osascript` AppleScript, or a connected reminders plugin on macOS.

## When to use
- Listing reminder lists or viewing upcoming/overdue reminders on macOS.
- Creating a new reminder with an explicit title, list, or due date.
- Completing, rescheduling, or deleting a specific reminder after confirming which item it is.

## When NOT to use
- On Windows or Linux hosts (Apple Reminders is macOS/iOS-only).
- For calendar events (use a Calendar tool/skill instead).
- Bulk-completing or deleting reminders without explicit user confirmation.

## Core rules
1. **Check OS first.** Confirm `uname -s` is `Darwin` before running `remindctl` or `osascript`.
2. **Verify CLI and permissions.** Check `command -v remindctl` (or `osascript`) and Reminders privacy access.
3. **Target explicit lists and IDs.** Never guess which list or duplicate reminder title the user meant.
4. **Verify dates and timezones.** State the exact due date/time and list when creating or rescheduling a reminder.
5. **Gate destructive changes.** Completing, editing, or deleting existing reminders requires explicit user confirmation unless the user named the exact item to act on.
6. **Bounded retries.** Max 3 attempts per step; stop immediately on macOS TCC permission denials.

## Workflow

### 1. Verify Platform & Tooling
- Check `uname -s`. If not `Darwin`, stop and report that Apple Reminders requires macOS.
- Check `command -v remindctl`; if unavailable, check `osascript` access to `"Reminders"`.

### 2. Inspect Lists & Items
- List available reminder lists (`remindctl lists` or AppleScript `get name of lists`).
- Query items in the target list (`remindctl list "<list>"` or filter by due status).
- If multiple reminders match a title, show their list, due date, and ID and ask the user to confirm.

### 3. Execute Read or Approved Write
- **Add reminder:** Specify title, target list, and optional due date/notes (`remindctl add ...` or `osascript`).
- **Complete / update / delete:** Target the exact reminder ID or unambiguous title after user confirmation.

### 4. Verify Postcondition
- Re-query the target list to confirm the new reminder appears or the targeted item's completion state updated.

## Approval & safety
- **Read-only (no approval needed):** Listing reminder lists, viewing reminders.
- **Write (confirm details):** Adding a new reminder (state title, list, and due date).
- **Modify / destructive (explicit approval):** Marking items complete, changing due dates, or deleting reminders.
- Do not read or quote unrelated personal reminders.

## Failure handling
- **Non-macOS host:** Stop and inform the user that Apple Reminders only runs on macOS.
- **Missing `remindctl`:** Fall back to `osascript` or ask if the user wants to install `remindctl`.
- **TCC / Reminders permission denied:** Stop and direct the user to *System Settings → Privacy & Security → Reminders* (or *Automation*) to grant access.
- **Invalid date format:** Normalize and confirm the date/time with the user before retrying (max 3 attempts).

## Report format
- **Goal**: requested reminder action
- **Actions taken**: commands run and target list
- **Verified state**: confirmed reminder title, list, due date, or completion status
- **Issues / needs from you**: OS limitation, permission prompt, or ambiguous item

## Examples

**Good**
> User: "Add 'Pay internet bill' to Personal due Friday at 9am."
> Verify `Darwin` + `remindctl` → check `Personal` list exists → add reminder with explicit date → re-list `Personal` to confirm it is scheduled for Friday 09:00 → report verified state.

**Bad**
> Marking a reminder complete when two lists both have an item named `'Call Alex'`, without checking which one the user meant.

## Quick checklist
- [ ] Confirmed macOS (`Darwin`) host
- [ ] Checked `remindctl` or `osascript` availability
- [ ] Target list and exact item disambiguated
- [ ] Dates and timezones confirmed
- [ ] Approval obtained for modifying/deleting items
- [ ] Postcondition verified by re-querying the list
- [ ] Retries ≤ 3
