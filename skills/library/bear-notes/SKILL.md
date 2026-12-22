---
name: bear-notes
description: Search, read, create, and tag Bear notes via the grizzly CLI or Bear
  URL scheme.
tags:
- notes
- macos
- openclaw-compat
usage_count: 5
last_used_at: '2026-12-07T18:48:00.542479+05:30'
---
# Bear Notes

Search, read, create, and tag notes in Bear using the local `grizzly` CLI, Bear's x-callback-url scheme, or a connected notes plugin on macOS.

## When to use
- Searching or reading Bear notes by title, ID, or `#tag` on macOS.
- Creating a new Bear note or adding tags/content to an existing note.
- Organizing notes with Bear's tag hierarchy.

## When NOT to use
- On Windows or Linux hosts (Bear is a macOS/iOS app).
- For Apple Notes (use `apple-notes`) or workspace Markdown files.
- Directly mutating Bear's internal SQLite database while Bear is running (risks data corruption).

## Core rules
1. **Check OS and tooling first.** Confirm macOS (`Darwin`) and `grizzly` CLI (or Bear app + `open "bear://..."` support).
2. **Never write to Bear's SQLite DB directly.** Use `grizzly` or Bear's `x-callback-url` API for all writes.
3. **Target explicit note IDs for edits.** Disambiguate duplicate titles by Bear note ID before appending or tagging.
4. **Protect API tokens.** If `BEAR_API_TOKEN` is used for `x-callback-url` actions that return data, never print or log the token.
5. **Gate destructive actions.** Trashing, archiving, or overwriting notes requires explicit user approval.
6. **Bounded retries.** Max 3 attempts per step; stop if Bear is not installed or locked.

## Workflow

### 1. Verify Platform & Tooling
- Confirm `uname -s` is `Darwin`.
- Check `command -v grizzly` and verify Bear is installed (`/Applications/Bear.app`).
- Check if `BEAR_API_TOKEN` is configured when token-gated actions are needed.

### 2. Search & Inspect
- Search notes by keyword or tag (`grizzly search "<query>"` or `grizzly list --tag "<tag>"`).
- Read a specific note by its unique ID (`grizzly get <id>`).
- If multiple notes match a title, list their IDs, titles, and tags and ask the user to choose.

### 3. Execute Approved Action
- **Create:** `grizzly create --title "<title>" --tags "<tag1,tag2>"` with the Markdown body.
- **Append / tag:** Target the verified note ID; confirm the change with the user before overwriting or trashing.

### 4. Verify Postcondition
- Re-read the note by ID (`grizzly get <id>`) or search by title/tag to confirm creation, content, or tag updates landed.

## Approval & safety
- **Read-only (no approval needed):** Searching notes, listing tags, reading a requested note.
- **Write (confirm title/tags/content):** Creating a new note or appending text/tags.
- **Destructive (explicit approval every time):** Overwriting note text, archiving, or trashing notes.
- Never expose `BEAR_API_TOKEN` or unrelated private notes in outputs.

## Failure handling
- **Non-macOS host (Windows/Linux):** Stop immediately and report that Bear requires macOS.
- **Missing `grizzly` CLI or Bear.app:** Report the missing dependency and do not attempt raw SQLite writes.
- **Token required / auth error:** Ask the user to set `BEAR_API_TOKEN` from Bear's settings; do not retry in a loop.
- **Note ID not found:** Re-search by keyword and ask the user to confirm the target note.

## Report format
- **Goal**: requested Bear Notes action
- **Actions taken**: `grizzly` or URL-scheme commands executed
- **Verified state**: confirmed note ID, title, and tags
- **Issues / needs from you**: OS limitation, missing token/CLI, or disambiguation needed

## Examples

**Good**
> User: "Find my Bear note tagged #architecture and add #reviewed."
> Verify `Darwin` + `grizzly` → `grizzly list --tag architecture` → 1 match (`ID: 9F2A`, "System Architecture") → user confirms → add `#reviewed` → `grizzly get 9F2A` confirms `#reviewed` is present.

**Bad**
> Opening Bear's SQLite file with `sqlite3` to `UPDATE ZSFNOTE` directly, or acting on Windows without checking the OS.

## Quick checklist
- [ ] Confirmed macOS (`Darwin`) host
- [ ] Verified `grizzly` CLI or Bear URL scheme availability
- [ ] Disambiguated note by unique ID before editing
- [ ] No direct SQLite writes attempted
- [ ] Approval obtained for edits, overwrites, or trash actions
- [ ] Postcondition verified via `grizzly get`
- [ ] Retries ≤ 3
