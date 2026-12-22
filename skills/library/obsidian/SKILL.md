---
name: obsidian
description: Read, search, create, and organize Markdown notes inside a local Obsidian vault.
tags: [obsidian, notes, openclaw-compat]
---

# Obsidian

Read, search, and organize Markdown notes inside a local Obsidian vault safely. The vault filesystem and `obsidian-cli` output are the source of truth—never guess vault paths, note contents, or wikilinks.

## When to use
- Searching notes, tags, or YAML frontmatter in a local Obsidian vault.
- Reading note contents, resolving `[[wikilinks]]`, or listing vault structure.
- Creating, updating, or organizing Markdown notes inside the user's vault.

## When NOT to use
- Cloud-hosted Notion workspaces (use `notion`).
- General codebase editing outside an Obsidian vault (use standard file editing tools).

## Core rules
1. **Locate the vault first.** Confirm the exact vault root directory before reading or writing any note.
2. **Respect Obsidian syntax.** Preserve existing YAML frontmatter (`---`), `[[wikilinks]]`, `#tags`, and callouts unless asked to change them.
3. **Never overwrite silently.** Check whether a target note already exists before creating or writing.
4. **Gate destructive or bulk edits.** Reading and searching are free; creating, overwriting, moving, or deleting notes requires user confirmation of the path and change.
5. **Verify every write.** Re-read the modified file or confirm via `obsidian-cli` / filesystem check after writing.
6. **Stay inside the vault.** Do not read or modify files outside the designated vault root or touch `.obsidian/` plugin configs unless explicitly asked.

## Workflow

### 1. Verify Vault & Tools
- Identify the vault root path (from user prompt, environment, or `obsidian-cli print-default` if `obsidian-cli` is installed).
- Confirm the vault directory exists and is readable/writable; check if `.obsidian/` is present to confirm it is an Obsidian vault.

### 2. Search & Read
- Use `obsidian-cli search` / `obsidian-cli search-content` when available, or workspace search (`rg` / `Select-String` / file read) scoped to `.md` files in the vault.
- Read target notes completely before editing so frontmatter, headings, and backlinks are preserved.
- When resolving `[[Note Name]]` or `[[Note Name#Heading]]`, search for matching filenames (case-insensitive) across the vault.

### 3. Create, Update, or Move (After Approval)
- Confirm the exact relative path, frontmatter, and content changes with the user before writing.
- Use `obsidian-cli create` / `obsidian-cli move` (which updates internal wikilinks when supported) or direct file write/edit tools for Markdown content.
- Keep filenames and folder conventions consistent with the existing vault (e.g., daily notes `YYYY-MM-DD.md`).

### 4. Verify Postcondition
- Read back the written or moved note (or check file existence and line count) to verify frontmatter validity and intact Markdown structure.
- If a note was moved or renamed, verify whether any `[[wikilinks]]` need updating and report them.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | List vault folders, search text/tags, read notes, inspect frontmatter | No approval needed |
| Content write | Create new note, append to daily note, edit a section | Confirm target path and summary/diff of changes |
| High-impact | Overwrite existing note, delete/trash note, bulk rename/move, edit `.obsidian/` | Explicit user approval for exact paths every time |

- Never expose unrelated private journal/vault notes in your summary.
- Never delete `.obsidian/` workspace state or sync metadata.

## Failure handling
- **Vault path missing or ambiguous**: Ask the user for the exact vault directory path; do not guess.
- **`obsidian-cli` not installed**: Fall back to direct filesystem search/read/write tools on `.md` files inside the vault, and note that automatic wikilink refactoring on move is unavailable.
- **Permission denied / file locked by Obsidian Sync/iCloud**: Stop after 1–2 checks and ask the user to close conflicting sync locks or grant permissions.
- **Duplicate note names**: List all matching paths and ask the user which note to target.

## Report format
- **Goal**: what was requested
- **Actions taken**: numbered list of searches, reads, or approved file changes with vault-relative paths
- **Verified state**: confirmed file paths, frontmatter/heading checks, or search match counts
- **Issues / needs from you**: ambiguous note matches, missing vault path, or pending approvals

## Examples

**Good**
> User: "Append today's standup bullets to my daily note."
> Locate vault `D:\Notes\Main` → check `Daily/2026-12-18.md` exists and read its tail → confirm append content with user → append bullets → read back last 15 lines of `Daily/2026-12-18.md` → report verified path and added lines.

**Bad**
> Writing to `~/Documents/Obsidian/today.md` without checking where the user's vault actually lives, or overwriting an existing note without reading it first.

## Quick checklist
- [ ] Vault root path verified
- [ ] Existing note and YAML frontmatter read before editing
- [ ] User approved target path and write/move/delete scope
- [ ] Written/moved file re-read to verify contents
- [ ] Retry count <= 3
