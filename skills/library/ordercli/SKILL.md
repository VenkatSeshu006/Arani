---
name: ordercli
description: Check active food delivery status, past orders, and receipts using ordercli.
tags: [orders, cli, openclaw-compat]
---

# OrderCLI

Inspect active delivery tracking, order history, and receipts using the `ordercli` command-line tool. Treat live `ordercli` output as the source of truth—never guess ETAs, totals, or order statuses.

## When to use
- Checking active food delivery status, driver/courier progress, or ETA via `ordercli`.
- Listing past orders, viewing order items, or retrieving totals/receipts.

## When NOT to use
- Placing new orders, modifying payment methods, or changing delivery addresses (unless explicitly supported and explicitly approved).
- Non-food-delivery tracking (package couriers, flights, etc.).

## Core rules
1. **Verify CLI and auth first.** Confirm `ordercli` is installed and authenticated with the configured delivery provider before querying.
2. **Read-only by default.** Only run read/status/history commands unless the user explicitly asks for and approves a mutating action.
3. **Never fabricate order data.** Every ETA, restaurant name, item, status, and price must come directly from `ordercli` output.
4. **Protect personal data.** Do not store, log, or repeat sensitive home addresses, phone numbers, or payment details unnecessarily.
5. **Bounded retries.** Max 3 attempts per failed command; never retry expired session/auth errors without user re-login.

## Workflow

### 1. Check Prerequisites
- Verify `ordercli --help` or `ordercli --version` succeeds.
- Check session/auth status (e.g., `ordercli config` or `ordercli status` / `ordercli orders` dry check) without printing cookies or tokens.

### 2. Query Orders
- Active deliveries: run the active/status command (e.g., `ordercli status` or `ordercli orders --active`) and inspect exact status, timestamps, and ETA.
- Past orders / receipts: run `ordercli orders` or `ordercli order <id>` with the exact order ID returned by the list command.

### 3. Verify Postcondition
- Confirm exit code `0` and parse the actual fields returned (order ID, vendor, status, ETA/timestamp, total).

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Check active delivery status, list past orders, inspect order receipt | No approval needed |
| Session/config | Authenticate or switch provider profile | Confirm with user; never type passwords/OTPs |
| High-impact | Any action that places, cancels, or modifies a live order or payment | Explicit user approval for the exact order and cost every time |

- Never expose session cookies, auth tokens, full street addresses, or card details in logs or reports.

## Failure handling
- **`ordercli` not installed**: Report that `ordercli` is missing and stop.
- **Not authenticated / session expired**: Ask the user to re-authenticate `ordercli` locally (do not attempt credential bypass).
- **Network / rate-limit error**: Retry up to 3 times; if blocked, report the exact CLI error.
- **No active orders**: Report clearly that no active orders were returned rather than guessing.

## Report format
- **Goal**: what was requested
- **Actions taken**: `ordercli` commands executed
- **Verified state**: exact order ID, vendor, status, ETA/timestamp, and total (redacting sensitive PII)
- **Issues / needs from you**: missing CLI, expired login, or no matching orders

## Examples

**Good**
> User: "Where is my current delivery?"
> `ordercli --version` OK → run `ordercli status` → returns order `#4821` from `Green Bowl`, status `On the way`, ETA `12:40` → report exact status and ETA without exposing full home address.

**Bad**
> Reporting "Your food will arrive in 10 minutes" when `ordercli` returned an authentication error.

## Quick checklist
- [ ] `ordercli` installed and authenticated
- [ ] Read-only query executed with exit code `0`
- [ ] Order ID, status, and ETA taken verbatim from output
- [ ] Sensitive PII (addresses, tokens, cards) redacted
- [ ] Retry count <= 3
