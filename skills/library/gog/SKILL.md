---
name: gog
description: Access Google Workspace services (Gmail, Calendar, Drive, Docs, Sheets)
  via the gog CLI.
tags:
- google
- workspace
- openclaw-compat
usage_count: 46
last_used_at: '2026-12-15T16:28:45.055248+05:30'
---

# Gog

Query and manage Google Workspace resources—Gmail, Calendar, Drive, Contacts, Docs, and Sheets—using the `gog` CLI (or connected Google Workspace MCP/plugins). Reads run freely with bounded queries; sending emails, sharing files, or modifying events/sheets require explicit user approval.

## When to use
- Searching or reading Gmail threads, Calendar events, Drive files, Docs, or Sheets via `gog`.
- Drafting or sending emails, creating/updating calendar events, or editing Drive/Sheets resources when requested.

## When NOT to use
- Local IMAP/SMTP email accounts outside Google Workspace (use `himalaya`).
- When `gog` is unauthenticated and the user has a native Google Workspace plugin/MCP connected that already covers the action (prefer the authenticated route, or `/connect gog` if needed).

## Core rules
1. **Verify CLI and account first.** Confirm `gog` is installed and check which Google account is active before querying or mutating.
2. **Bound all searches.** Always limit list/search queries (e.g., max results, date range, or folder ID) so you do not dump thousands of emails or files.
3. **Gate all external writes and sends.** Sending emails, inviting attendees, sharing Drive files, deleting items, or overwriting Docs/Sheets require explicit user approval with exact recipients, subjects, times, or ranges.
4. **Prefer drafts over direct sends.** When composing an email, offer a draft or show the exact To/Subject/Body for confirmation before sending.
5. **Protect sensitive data.** Emails, calendar invites, and Drive docs often contain private/PII data; quote only what is necessary for the task.
6. **Bounded retries.** Max 3 attempts on transient network/API errors, then stop and report.

## Workflow

### 1. Check Prerequisites & Auth
- Check binary: `gog --version` (or `which gog` / `Get-Command gog`).
- Verify active account/auth: `gog auth status` (or `gog whoami`).
- If unauthenticated, guide the user to run `gog auth login` (or `/connect` if using a managed connector); never ask for raw passwords or OAuth client secrets in chat.

### 2. Read & Inspect (Read-only)
- Run bounded queries for the requested service:
  - Gmail: search by sender/subject/date with a small result limit.
  - Calendar: list events for the explicit date/time window and timezone.
  - Drive/Docs/Sheets: search by filename/ID, then read the target document or cell range.

### 3. Approve & Execute Write Action
- Present a clear preview of the exact mutation:
  - Email: `To`, `Cc`, `Subject`, and full `Body`
  - Calendar: `Title`, `Start/End` with timezone, `Attendees`
  - Sheets/Drive: `File ID`, `Range`, exact values or sharing permissions
- Wait for explicit user approval, then run the `gog` write command.

### 4. Verify Postcondition
- Re-read the created/updated resource (e.g., fetch sent message ID, list the calendar event, or read back the updated Sheet range) to confirm it landed accurately.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `gog auth status`, searching Gmail, listing Calendar events, reading Drive/Sheets | No approval needed |
| Draft / local export | Creating a Gmail draft or exporting a Doc locally to a new file | Confirm target path/draft |
| External write / send | Sending email, creating/updating/deleting Calendar events with attendees, sharing Drive files, editing Sheets | Explicit user approval with exact details every time |

## Failure handling
- **Missing `gog` CLI**: Report that `gog` is not installed on `PATH` and check if an alternative Google Workspace plugin is available.
- **Expired OAuth / 401 / insufficient scopes**: Report which scope or account failed and ask the user to re-authenticate (`gog auth login`).
- **Rate limit (429) or timeout**: Retry up to 3 times; if still failing, report and stop.
- **Ambiguous account or timezone**: Ask the user to confirm the target account or timezone rather than guessing.

## Report format
- **Account & service**: Google account email and service(s) accessed
- **Actions taken**: read queries or approved write operations executed
- **Verified result**: observed messages, events, or updated resource ID/link
- **Issues / pending**: missing auth, unconfirmed recipients, or errors

## Examples

**Good**
> User: "Check my calendar for tomorrow and email Alex to confirm our 2pm sync."
> Verifies `gog auth status` → lists tomorrow's events in user's timezone → confirms 2:00 PM sync exists → drafts email to Alex with exact To/Subject/Body → asks user for approval → sends on approval → verifies sent message ID.

**Bad**
> Sends an email to `alex@company.com` without verifying which Alex, without showing the email body for approval, or without checking the timezone on the calendar invite.

## Quick checklist
- [ ] `gog` binary and active Google account verified
- [ ] Search queries bounded by limit/date
- [ ] Exact To/Subject/Body, event times, or Sheet ranges confirmed before write
- [ ] No raw OAuth tokens or secrets printed
- [ ] Post-write state verified via read-back
- [ ] Retry count <= 3
