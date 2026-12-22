---
name: apple-notes
description: Search, read, create, and organize Apple Notes via local macOS CLI or
  AppleScript tools.
tags:
- notes
- macos
- openclaw-compat
usage_count: 5
last_used_at: '2026-12-07T18:48:00.539526+05:30'
---
# Apple Notes

Search, read, create, and organize notes in Apple Notes using local macOS utilities (`memo` CLI or `osascript` AppleScript) or a connected notes plugin. Operates only on macOS hosts where Apple Notes is available.

## When to use
- Listing folders or searching Apple Notes by title or keyword on macOS.
- Reading the contents of a specific note.
- Creating a new note or appending to an existing note in a specified folder.

## When NOT to use
- On Windows or Linux hosts (Apple Notes and `osascript` are macOS-only).
- For Bear Notes (use `bear-notes`) or plain Markdown files in the workspace.
- Bulk-deleting or overwriting large sets of notes without explicit per-note confirmation.

## Core rules
1. **Check OS first.** Confirm the host is macOS (`uname -s` == `Darwin`) before attempting `memo` or `osascript`.
2. **Verify tool availability.** Prefer `memo` if installed; otherwise fall back to `osascript -e 'tell application "Notes" ...'`.
3. **Disambiguate before editing.** Notes often share titles across folders/accounts (iCloud vs On My Mac); confirm the account and folder first.
4. **Never overwrite silently.** Confirm before modifying or deleting existing note content.
5. **Respect privacy.** Only read and quote notes relevant to the user's request.
6. **Bounded retries.** Max 3 attempts per step; if macOS Automation permissions are denied, stop and instruct the user.

## Workflow

### 1. Verify Platform & Tooling
- Check OS (`uname -s`). If not `Darwin`, stop immediately and report the macOS platform requirement.
- Check `command -v memo` or `command -v osascript`.
- Verify Notes access (e.g., `memo notes` or `osascript -e 'tell application "Notes" to get name of folders'`).

### 2. Locate Target Folder or Note
- List folders/accounts first so you know where the note lives.
- Search by title or keyword (`memo notes -s "<query>"` or AppleScript `notes whose name contains "<query>"`).
- If multiple notes match, list their titles, folders, and modification dates and ask the user to pick one.

### 3. Execute Read or Approved Write
- **Read:** Fetch the note body and present only the requested content.
- **Create:** Use `memo` or `osascript` targeting the explicit account and folder (default to the user's named folder or ask if unspecified).
- **Update / Delete:** Show the target note title, folder, and planned change; execute only after explicit user approval.

### 4. Verify Postcondition
- Re-query the target folder or note (`memo` / `osascript`) to confirm the note exists with the expected title/content.

## Approval & safety
- **Read-only (no approval needed):** Listing folders, searching titles, reading the requested note.
- **Write (confirm target & content):** Creating a new note or appending to a note.
- **Destructive (explicit approval every time):** Overwriting note body, moving across accounts, or deleting notes.
- Do not browse unrelated personal notes or quote private content outside the task scope.

## Failure handling
- **Non-macOS host (Windows/Linux):** Stop immediately; explain that Apple Notes requires macOS and ask if the user wants to export/use local Markdown files instead.
- **Missing `memo` CLI:** Fall back to `osascript`, or report that neither tool is available.
- **Automation permission denied (`-1743`):** Stop and ask the user to grant Terminal/host app permission under *System Settings → Privacy & Security → Automation → Notes*.
- **Locked/encrypted notes:** Apple Notes cannot be read via AppleScript while locked; inform the user and do not retry.

## Report format
- **Goal**: requested Apple Notes operation
- **Actions taken**: commands run and target account/folder
- **Verified state**: note title/folder confirmed after action
- **Issues / needs from you**: platform blocks, permission prompts, or disambiguation needed

## Examples

**Good**
> User: "Create a note titled 'Sprint Retro' in my Work folder."
> Verify `Darwin` + `memo` → confirm `Work` folder exists → create note → re-list `Work` folder to verify `'Sprint Retro'` appears → report success.

**Bad**
> Attempting `osascript` on Windows without checking the OS, or overwriting a note named `'Todo'` when three folders each have a `'Todo'` note.

## Quick checklist
- [ ] Confirmed macOS (`Darwin`) host
- [ ] Checked `memo` or `osascript` availability
- [ ] Disambiguated account, folder, and note title
- [ ] Approval obtained for creates, edits, or deletes
- [ ] Postcondition verified by re-reading folder/note
- [ ] Retries ≤ 3
