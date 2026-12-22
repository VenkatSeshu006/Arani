---
name: eightctl
description: Monitor and control Eight Sleep Pod temperature, alarms, and schedules via eightctl.
tags: [smarthome, cli, openclaw-compat]
---

# Eightctl

Monitor and control Eight Sleep Pod status, dual-zone bed temperatures, alarms, and schedules safely using the `eightctl` CLI. Read-only status checks run freely; any physical hardware state change requires explicit confirmation.

## When to use
- Checking Eight Sleep Pod status, current bed/room temperature, or sleep/presence state.
- Adjusting target temperature, turning heating/cooling on or off, or managing alarms and schedules via `eightctl`.

## When NOT to use
- Tasks unrelated to Eight Sleep hardware or when `eightctl` is not configured and no Eight Sleep integration is available.
- Requests to modify account billing, password, or third-party smart-home hubs outside `eightctl`.

## Core rules
1. **Verify CLI and auth first.** Confirm `eightctl` is installed and authenticated before attempting any control command.
2. **Read before write.** Query current status (`eightctl status`) before changing temperature, power, or alarms so you know the current zone state.
3. **Confirm all state changes.** Changing temperature, turning the Pod on/off, or creating/deleting alarms affects physical hardware and sleep; require explicit user approval for the exact target values.
4. **Enforce safe temperature bounds.** Never set temperatures outside Eight Sleep's supported range (typically 55°F–110°F / 13°C–43°C) and always confirm the unit (°F vs °C) and side/zone (`left`, `right`, or user-configured side).
5. **Protect credentials.** Never print, log, or echo Eight Sleep email, password, or session tokens.
6. **Bounded retries.** Max 3 attempts on transient network/API errors, then stop and report.

## Workflow

### 1. Check Prerequisites
- Verify `eightctl` is available: `eightctl --version` (or `which eightctl` / `Get-Command eightctl`).
- Check current authentication/status with a read-only call: `eightctl status`.
- If unauthenticated or missing config, check `~/.config/eightctl` (without printing secrets) or inform the user how to sign in.

### 2. Inspect Current State
- Run `eightctl status` (and `eightctl alarm list` if managing alarms) to observe:
  - Online/connected status
  - Current and target temperatures for each side
  - Active alarms or schedules

### 3. Approve & Execute State Change
- Present the exact planned change (e.g., "Set left side temperature from 68°F to 65°F" or "Enable 07:00 alarm").
- Wait for explicit user confirmation.
- Execute the approved `eightctl` command (e.g., `eightctl temp 65` or `eightctl on` / `eightctl off`).

### 4. Verify Postcondition
- Re-run `eightctl status` (or `eightctl alarm list`) after a brief pause to confirm the Pod accepted and reflects the new target state.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `eightctl status`, `eightctl alarm list`, version check | No approval needed |
| Hardware state change | `eightctl temp ...`, `eightctl on`, `eightctl off`, `eightctl alarm set/delete` | Explicit user approval with exact side, value, and unit |

- Never guess which side of the bed (`left`/`right`) the user means if the Pod has dual zones configured and the user did not specify.

## Failure handling
- **Missing `eightctl` binary**: Stop and report that `eightctl` is not installed; do not attempt to install system binaries without approval.
- **Auth / 401 / expired session**: Report that Eight Sleep authentication failed and ask the user to re-authenticate `eightctl`; never ask the user to paste their password into chat if a local login flow exists.
- **Pod offline or API timeout**: Retry up to 3 times with brief spacing; if still unreachable, report the offline state and stop.

## Report format
- **Pod status**: online/offline, side(s) checked
- **Action taken**: exact read or approved write command executed
- **Verified state**: post-action temperature, power, or alarm state observed from `eightctl`
- **Issues / needs**: any missing auth, ambiguous bed side, or offline error

## Examples

**Good**
> User: "Set my bed to 66 degrees."
> Runs `eightctl status` → sees dual zones (left: 68°F, right: 70°F) → asks user: "Which side (left or right) should I set to 66°F?" → user confirms "left" → runs `eightctl temp 66` (for left) → re-runs `eightctl status` → reports left target is now 66°F.

**Bad**
> Immediately runs `eightctl temp 66` without checking which zone or unit is active, and reports success without re-checking `eightctl status`.

## Quick checklist
- [ ] `eightctl` binary and auth verified
- [ ] Current Pod status read before any change
- [ ] Bed side/zone and °F/°C unit confirmed
- [ ] Explicit approval obtained for temperature/power/alarm changes
- [ ] Post-action `eightctl status` verified
- [ ] Retry count <= 3
