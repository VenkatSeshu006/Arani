---
name: gifgrep
description: Search and download animated GIFs from providers like Tenor or Giphy via gifgrep.
tags: [media, cli, openclaw-compat]
---

# Gifgrep

Search for animated GIFs by keyword, inspect metadata, and download selected GIF assets to explicit local paths using the `gifgrep` CLI. Keep searches bounded, never leak API keys, and verify downloaded files on disk.

## When to use
- Searching Tenor, Giphy, or supported providers for animated GIFs by keyword or tag.
- Downloading one or more selected GIF files into a workspace asset folder.

## When NOT to use
- Creating or editing custom meme images from local templates (use `meme-maker`).
- Searching stock photography, SVG icons, or non-GIF video clips.

## Core rules
1. **Verify CLI and provider key.** Confirm `gifgrep` is installed and required provider credentials (e.g., `GIPHY_API_KEY` or `TENOR_API_KEY`) are configured without printing key values.
2. **Bound search results.** Always pass a reasonable result limit (e.g., `--limit 5` or `10`) so terminal output stays readable.
3. **Download only to explicit paths.** Never download GIFs to arbitrary or system directories; save only to a user-specified workspace path.
4. **Confirm before overwriting.** Ask before overwriting an existing `.gif` file at the target path.
5. **Verify downloaded files.** Check that every downloaded `.gif` exists, is non-empty, and has a valid size/extension before reporting completion.
6. **Bounded retries.** Max 3 attempts on transient network or rate-limit errors, then stop and report.

## Workflow

### 1. Check Prerequisites
- Verify `gifgrep` binary: `gifgrep --version` (or `gifgrep --help`).
- Confirm provider API key/environment is configured if the chosen provider requires one (check presence only, never echo the key).

### 2. Search & Preview (Read-only)
- Run a bounded search:
  - `gifgrep search "celebration" --limit 5`
- Present the top candidate titles, dimensions, and URLs/IDs so the user can pick one if they did not specify "download the first match".

### 3. Download Approved Asset
- Save to the explicit workspace path:
  - `gifgrep download <id-or-url> --out assets/celebration.gif` (or `curl -L` to the explicit target if `gifgrep` outputs URLs).
- Confirm before overwriting if `assets/celebration.gif` already exists.

### 4. Verify Output
- Verify the file exists on disk and is non-empty (e.g., `ls -lh assets/celebration.gif` or `Get-Item assets/celebration.gif`).

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `gifgrep --version`, `gifgrep search "..." --limit 5` | No approval needed |
| New local file | Downloading a selected GIF to a requested workspace path | Proceed when user requested the download/path |
| Overwrite / bulk | Overwriting an existing file or downloading > 5 assets | Explicit user approval first |

- Do not download executable files or follow unverified redirects outside the GIF provider CDN.

## Failure handling
- **Missing `gifgrep` binary**: Stop and report that `gifgrep` is not installed on `PATH`.
- **Missing API key / 401 / 403**: Inform the user which provider key is missing or invalid; never ask them to paste secrets into chat if they can set env vars locally.
- **No results or rate limit (429)**: Retry up to 3 times on transient errors; for empty results, report "no matches found" and suggest broader keywords.

## Report format
- **Query & provider**: search terms and provider used
- **Results / downloaded file**: clickable local file path(s) and file size, or candidate list
- **Verification**: confirmed file exists and is non-empty
- **Issues**: missing CLI, missing key, or network block if any

## Examples

**Good**
> User: "Find a 'thumbs up' GIF and save the one I pick to `assets/thumbs.gif`."
> Checks `gifgrep --version` → runs `gifgrep search "thumbs up" --limit 5` → presents 5 options with IDs/URLs → user picks #2 → downloads to `assets/thumbs.gif` → verifies `assets/thumbs.gif` is 412 KB → reports path and size.

**Bad**
> Downloads 25 GIFs into the repo root without asking, overwrites an existing `demo.gif`, or prints `$env:GIPHY_API_KEY` while debugging.

## Quick checklist
- [ ] `gifgrep` CLI and provider auth checked (without printing keys)
- [ ] Search results bounded (`--limit`)
- [ ] Download saved only to explicit workspace path
- [ ] Existing files not overwritten without approval
- [ ] Downloaded `.gif` verified non-empty on disk
- [ ] Retry count <= 3
