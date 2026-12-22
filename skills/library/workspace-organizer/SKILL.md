---
name: workspace-organizer
description: Organize workspace files and directories.
tags:
- organize
- organise
- move
- rename
- folders
- directory
usage_count: 25
last_used_at: '2026-12-21T13:42:43.261903+05:30'
---
# Workspace Organizer

Inspect workspace files and directories, propose a concrete source-to-destination mapping, check for collisions and broken references, and execute approved moves or renames safely. Never infer permission to delete files.

## When to use
- Organizing cluttered directories, grouping files by type/topic, or renaming files consistently.
- Restructuring folders inside an active workspace.

## When NOT to use
- Refactoring source code imports/modules across a codebase without updating language-specific references (pair with `spec-driven-development` and run tests).
- Deleting files unless the user explicitly names what to delete and approves it.

## Core rules
1. **Inspect before proposing.** List actual files, sizes, and git status before designing any folder structure.
2. **Propose a concrete mapping first.** Show `source -> destination` before moving/renaming files when the structure is user-facing or non-trivial.
3. **Protect existing files.** Check every destination path for collisions; never silently overwrite an existing file.
4. **Never infer delete permission.** Organizing means moving or archiving, not deleting—even for apparent duplicates or temp files—unless explicitly approved.
5. **Check references.** Search for hardcoded paths in scripts, configs, or markdown links that a move/rename could break.
6. **Verify final tree.** Confirm every moved file exists at its destination and no unintended files were lost.

## Workflow

### 1. Inventory (Read-only)
- List the target directory tree and check `git status` (if a git repo) so tracked vs untracked files are clear.
- Identify naming patterns, file types, and any potential filename collisions.
- Check for references to target files (`rg` for filenames/paths in configs, scripts, docs).

### 2. Plan & Approve Mapping
- Build a concise `source -> destination` table or list.
- Flag any collisions, hidden/system files (`.git`, `.env`, `node_modules`), or references that will need updating.
- Get user approval before executing bulk moves, renames, or any deletions.

### 3. Execute & Verify
- Create target directories (`mkdir -p` / `New-Item -ItemType Directory`) and move files (`git mv` for tracked files when appropriate, otherwise `mv` / `Move-Item`) without overwriting (`-n` / collision check).
- Update any approved broken path references.
- List the resulting directory tree and confirm file counts match (zero missing files).

## Approval & safety
- **Read-only**: listing directories, checking `git status`, and proposing a mapping require no approval.
- **Move / rename**: require user approval for bulk reorganizations or ambiguous mappings; never overwrite existing destinations.
- **Delete**: always require explicit user approval naming the exact files/directories to delete.
- **Protected dirs**: never move or alter `.git/`, `.venv/`, `node_modules/`, or credential files unless explicitly instructed.

## Failure handling
- **Destination collision**: stop and ask whether to rename (e.g., suffix), skip, or overwrite—never overwrite silently.
- **Locked file / permission error**: report the exact path and OS error (e.g., file open in another process on Windows); do not force-delete.
- **Broken references discovered**: list affected files and ask before editing code/configs outside the organization scope.

## Report format
- **Scope**: target directory organized
- **Mapping executed**: `source -> destination` summary (counts and key folders)
- **Verified state**: final directory listing and confirmation that file count is preserved
- **Skipped / needs input**: collisions, locked files, or unapproved deletions

## Examples

**Good**
> Inspected `docs/` (14 files). Proposed moving 6 PDFs to `docs/specs/` and 8 notes to `docs/notes/` (0 collisions, 1 markdown link to update). User approved. Moved files, verified all 14 exist in destination folders, and confirmed `docs/` count matches.

**Bad (do not do this)**
> Moved files with `mv -f` overwriting an existing `notes.md`, deleted `old_draft.txt` without asking, and didn't verify the final directory contents.

## Quick checklist
- [ ] Workspace inventory and `git status` inspected
- [ ] Concrete `source -> destination` mapping prepared
- [ ] Destination collisions checked (no silent overwrites)
- [ ] No inferred deletions
- [ ] Final file counts and destinations verified
