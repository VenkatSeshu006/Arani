---
name: 1password
description: Read and manage 1Password vaults, items, and secret references via the op CLI.
tags: [secrets, cli, openclaw-compat]
---

# 1Password

Query 1Password vaults, inspect item metadata, resolve secret references, and perform approved item updates using the local `op` CLI. Never expose raw secret values in logs, files, or responses unless the user explicitly asks to reveal a specific field.

## When to use
- Listing vaults, searching items, or checking item metadata (titles, fields, tags, URLs).
- Resolving `op://vault/item/field` secret references into an approved command or environment.
- Creating, updating, or archiving an item when the user explicitly requests and approves the change.

## When NOT to use
- Secrets stored in `.env` files, OS keychains, or cloud KMS outside 1Password.
- Bulk-exporting entire vaults or dumping all credentials to disk.
- Automating login into a website when a browser or dedicated `/connect` integration is expected.

## Core rules
1. **Verify CLI and session first.** Confirm `op --version` and `op whoami` before running any vault command.
2. **Default to masked/metadata reads.** Use `op item get <item> --format json` or list commands without revealing concealed fields unless explicitly requested.
3. **Prefer secret references over plaintext.** Use `op run` or `op://` references instead of copying raw secrets into files, shell history, or chat output.
4. **Never log or echo raw secrets.** Redact tokens, passwords, and private keys in command outputs and summaries.
5. **Gate all writes and reveals.** Creating, editing, deleting, or revealing concealed fields requires explicit user approval for that specific item.
6. **Bounded retries.** Max 3 attempts per step; never retry failed auth in a loop.

## Workflow

### 1. Check Prerequisites & Session
- Run `op --version` to verify the 1Password CLI is installed.
- Run `op whoami` (or `op account list`) to confirm an active authenticated session or service account (`OP_SERVICE_ACCOUNT_TOKEN`).
- If unauthenticated, ask the user to sign in (`eval $(op signin)` or desktop app biometric unlock) rather than prompting for their master password in chat.

### 2. Scope & Read Safely
- List vaults with `op vault list` or search items with `op item list --vault "<vault>"`.
- Inspect structure without revealing secrets using `op item get "<item>" --vault "<vault>" --fields label,type` or `--format json` (inspecting non-secret metadata only).
- If multiple items share a name, disambiguate by item ID and vault before proceeding.

### 3. Execute Approved Action
- **Injecting secrets into a process:** Prefer `op run --env-file=.env.tpl -- <command>` so raw values never touch disk or stdout.
- **Reading a specific secret:** Only use `op read "op://<vault>/<item>/<field>"` when the user explicitly requests the value or needs it piped to an approved target.
- **Creating or editing items:** Run `op item create` or `op item edit` with explicit `--vault` and `--title` flags only after user approval.

### 4. Verify Postcondition
- Confirm the command exit code and verify non-secret state (e.g., `op item get "<id>" --fields title,updated_at` or target process health) without printing secret values.

## Approval & safety
- **Read-only (no approval needed):** `op --version`, `op whoami`, `op vault list`, `op item list`, metadata-only `op item get`.
- **Reveal / inject (confirm scope):** `op read`, `op item get --reveal`, `op run`. Confirm which item, field, and destination will receive the secret.
- **Write / destructive (explicit approval every time):** `op item create`, `op item edit`, `op item delete`, `op item archive`, `op vault create/delete`.
- Never ask the user to paste their 1Password master password, Secret Key, or recovery code into chat.

## Failure handling
- **`op` not found:** Report that the 1Password CLI is missing and link installation instructions (`winget install AgileBits.1Password.CLI` / `brew install 1password-cli`).
- **Session expired / locked:** Stop and ask the user to unlock 1Password or run `op signin` locally. Do not retry more than 3 times.
- **Permission denied / vault not found:** List available vaults via `op vault list` and ask the user to confirm the exact vault or access grant.
- **Ambiguous item name:** Present matching item IDs and vaults and ask the user which one to target.

## Report format
- **Goal**: requested vault/item operation
- **Actions taken**: commands run (with any secret values redacted)
- **Verified state**: confirmed item ID, vault, or command outcome
- **Issues / needs from you**: missing auth, pending approval, or ambiguous items

## Examples

**Good**
> User: "Check if there is an API key item for Stripe in my Dev vault."
> Run `op whoami` → `op item list --vault Dev --categories "API Credential"` → match found (`Stripe Test Key`, ID `abc123`) → report title, ID, and vault without revealing the credential.

**Bad**
> Running `op item get "Stripe Test Key" --reveal` unprompted and pasting the raw API key into the chat response.

## Quick checklist
- [ ] `op --version` and `op whoami` verified
- [ ] Correct vault and unique item ID confirmed
- [ ] Secret references (`op://` / `op run`) preferred over plaintext
- [ ] Explicit approval obtained before revealing, creating, editing, or deleting
- [ ] No raw secrets printed in logs or final report
- [ ] Retries ≤ 3
