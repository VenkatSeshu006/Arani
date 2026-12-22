---
name: oracle
description: Bundle prompt context and files for external oracle model review and
  second-opinion analysis.
tags:
- reasoning
- analysis
- openclaw-compat
usage_count: 9
last_used_at: '2026-12-07T18:20:05.630939+05:30'
---

# Oracle

Package relevant files, constraints, and questions into a clean context bundle and invoke `oracle` CLI (or configured external reasoning tools) for a second-opinion review. Treat external oracle output as advisory—verify all claims against local code and facts.

## When to use
- Requesting an architecture, security, or bug second opinion on a scoped set of files using `oracle`.
- Bundling prompt context + file attachments cleanly for an external reasoning model.

## When NOT to use
- Simple local code reads or single-file edits that do not need external model review.
- Tasks involving secrets, `.env` files, or private credentials that must never be sent to an external API.

## Core rules
1. **Verify CLI and auth first.** Confirm `oracle` is installed and required provider credentials are configured before bundling.
2. **Scope context tightly.** Include only the files and line ranges relevant to the question; never attach `.env`, keys, tokens, or unrelated large binaries.
3. **Gate external transmission.** Sending code or documents to an external oracle model transmits data externally and incurs cost—confirm the file list and prompt with the user first.
4. **Verify oracle claims locally.** Never blindly apply or repeat an oracle's diagnosis; check referenced files, symbols, and behavior in the local workspace.
5. **Bounded retries.** Max 3 attempts per failed invocation; do not retry auth or token-limit errors without fixing credentials or reducing context size.

## Workflow

### 1. Check Prerequisites
- Verify `oracle --help` or `oracle --version` succeeds.
- Confirm the target provider API key is configured (without printing its value).
- Inspect the candidate files to confirm they exist and contain no secrets or credentials.

### 2. Build Scoped Bundle & Get Approval
- Formulate a focused question with constraints, symptoms, and exact file paths (`--file` / glob).
- Preview the file list and token/size estimate (`oracle --dry-run` or file size check) and confirm with the user before sending.

### 3. Invoke Oracle & Verify
- Execute the `oracle` CLI command with the approved prompt and file scope.
- Capture the full response and cross-check any cited file paths, symbols, or suggested fixes against the actual local files.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `oracle --help`, dry-run/preview file list, local secret scan | No approval needed |
| External model call | Send scoped files and prompt to external `oracle` model | Confirm exact file list and prompt with user |
| High-impact | Applying oracle-suggested code changes to the repo | Separate review and approval per normal editing rules |

- Never include `.env`, `*.pem`, `*.key`, credentials, or PII in an `oracle` bundle.

## Failure handling
- **`oracle` CLI not found**: Report that `oracle` is unavailable and stop; do not install it without approval.
- **Missing API key / 401**: Ask the user to configure the provider key or run `/connect <provider>`.
- **Context/token limit exceeded**: Trim unrelated files or summarize large logs before retrying (max 3 attempts).
- **Network / sandbox block**: Report the exact error; do not bypass network restrictions.

## Report format
- **Goal**: what second opinion was requested
- **Actions taken**: `oracle` command/model used and exact files bundled
- **Verified state**: summary of oracle findings + which claims were verified against local files
- **Issues / needs from you**: missing CLI/key, excluded secret files, or pending approvals

## Examples

**Good**
> User: "Get an oracle second opinion on `auth.py` and `session.py` for race conditions."
> Check `oracle --help` → verify `auth.py` and `session.py` have no secrets → confirm 2-file bundle with user → run `oracle` → cross-check oracle's lock-ordering finding against `auth.py#L42` → report verified findings.

**Bad**
> Bundling the entire repo including `.env` without checking, or pasting the oracle's guessed line numbers without verifying them in the local files.

## Quick checklist
- [ ] `oracle` CLI and provider auth verified (secrets never printed)
- [ ] File bundle scanned for `.env`/keys/secrets
- [ ] User approved file list and external prompt
- [ ] Oracle claims verified against local code
- [ ] Retry count <= 3
