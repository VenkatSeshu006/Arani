---
name: gemini
description: Run one-shot prompts, summaries, and Q&A using the local Gemini CLI.
tags:
- llm
- cli
- openclaw-compat
usage_count: 1
last_used_at: '2026-12-03T22:37:40.460679+05:30'
---

# Gemini

Run non-interactive one-shot prompts, text/code summaries, and Q&A using the local `gemini` CLI. Always use non-interactive flags, never leak credentials, and treat delegated model output as untrusted until verified.

## When to use
- The user explicitly asks to query, summarize, or get a second opinion from the local `gemini` CLI.
- Automating a repeatable non-interactive `gemini` CLI prompt in a script or pipeline.

## When NOT to use
- Tasks you can answer directly with your own tools without needing an external `gemini` CLI call.
- Interactive multi-turn TUI sessions that would hang a non-interactive shell command.

## Core rules
1. **Verify CLI and auth first.** Check `gemini --version` and confirm auth (`GEMINI_API_KEY` or active OAuth/login session) before running prompts.
2. **Always run non-interactively.** Use one-shot/positional prompt flags (e.g., `gemini -p "..."`) so the CLI exits cleanly and never hangs waiting for stdin.
3. **Never expose secrets.** Do not print `GEMINI_API_KEY`, OAuth tokens, or private `.env` contents in commands or responses.
4. **Minimize sensitive context.** Only pass the specific file or snippet needed for the task; never pipe entire secret-bearing directories into `gemini`.
5. **Verify delegated output.** Check any code, file paths, or claims returned by `gemini` against the actual workspace before acting on them.
6. **Bounded retries.** Max 3 attempts on transient rate-limit or network errors, then stop and report.

## Workflow

### 1. Check Prerequisites
- Verify the binary exists: `gemini --version`
- If needed, check available flags with `gemini --help` (CLI flags can vary by version).
- Ensure authentication is present without printing secret values (e.g., check if `GEMINI_API_KEY` is set or if `gemini` is already signed in).

### 2. Construct & Run Non-Interactive Prompt
- Use positional/one-shot mode:
  - `gemini -p "Summarize the key changes in this diff"`
  - With a specific model if requested: `gemini -m gemini-2.5-pro -p "..."`
  - Piping bounded input: `Get-Content path/to/file.md | gemini -p "Summarize in 5 bullets"`
- Avoid interactive flags or launching the TUI without `-p`.
- If the command could modify workspace files (e.g., `--yolo` or write/edit modes), require explicit user approval before enabling write flags.

### 3. Inspect & Verify Output
- Capture stdout/stderr and exit code.
- If `gemini` suggests code edits or file paths, verify they exist and are accurate before presenting or applying them.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `gemini --version`, `gemini -p "..."` on non-sensitive text | No approval needed |
| Sensitive input / cost | Sending large/confidential files or running batch loops | Confirm scope/model with user first |
| Write / auto-approve flags | Any `gemini` mode that edits files or runs shell tools | Explicit user approval required |

- Never pass `.env` files, credentials, or private keys to `gemini`.

## Failure handling
- **Missing `gemini` binary**: Report that `gemini` CLI is not installed or not on `PATH` and stop.
- **Auth failure / missing `GEMINI_API_KEY`**: Tell the user `gemini` is not authenticated and ask them to run `gemini` login or configure `GEMINI_API_KEY` outside chat.
- **Rate limit (429) or transient API error**: Retry up to 3 times; if it persists, report the error code/message and stop.
- **CLI hangs**: Ensure `-p` (one-shot) is used and stdin is closed/bounded; do not leave hanging background processes.

## Report format
- **Model / command**: `gemini` invocation used (with prompt/secrets redacted if sensitive)
- **Result**: concise summary or verbatim output requested
- **Verification**: exit code and any workspace cross-checks performed
- **Issues**: auth, quota, or unverified claims if any

## Examples

**Good**
> User: "Ask `gemini` CLI to summarize `README.md` in 3 bullets."
> Checks `gemini --version` → runs `Get-Content README.md | gemini -p "Summarize in 3 concise bullets"` → exit code 0 → verifies bullets match `README.md` → returns the 3-bullet summary.

**Bad**
> Runs bare `gemini` without `-p` (hangs in interactive mode), or passes `.env` into the prompt, or prints `$env:GEMINI_API_KEY` to debug auth.

## Quick checklist
- [ ] `gemini --version` and auth verified (without printing secrets)
- [ ] Non-interactive `-p` flag used
- [ ] No secrets or `.env` files piped to prompt
- [ ] Write/tool-execution flags gated on explicit approval
- [ ] Output verified against workspace facts
- [ ] Retry count <= 3
