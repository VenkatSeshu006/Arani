---
name: peekaboo
description: Capture screenshots, inspect UI elements, and automate desktop UI actions
  via peekaboo.
tags:
- ui-automation
- screenshot
- openclaw-compat
usage_count: 3
last_used_at: '2026-12-07T11:43:32.936439+05:30'
---

# Peekaboo

Capture window or screen snapshots, inspect accessibility trees, and perform approved desktop UI interactions using the `peekaboo` CLI. Treat fresh captures and accessibility output as the source of truth—never guess coordinates or UI state.

## When to use
- Taking macOS/desktop screenshots or inspecting live UI element trees via `peekaboo`.
- Performing targeted desktop clicks, typing, or window actions when `peekaboo` is the active automation CLI.

## When NOT to use
- Tasks with a direct API, CLI, or file-editing route (faster and more reliable than UI automation).
- When `skydive-desktop-steer` MCP tools are preferred on the current platform (e.g., Windows Skydive sessions).

## Core rules
1. **Verify CLI and permissions first.** Confirm `peekaboo` is installed and Screen Recording / Accessibility permissions are granted before acting.
2. **Capture before acting.** Inspect the current window or accessibility tree (`peekaboo see` / `peekaboo image`) before clicking or typing.
3. **Never guess coordinates.** Target UI element IDs from `peekaboo see` or verified bounding boxes—never blind coordinates.
4. **Gate state-changing input.** Screenshots and element inspection are free; typing text, clicking submit/send/delete, or changing system settings requires user approval.
5. **Verify after every action.** Re-capture or re-inspect the target window after each action to confirm the expected UI state change.
6. **Bounded retries.** Max 3 attempts per step; never repeat an identical failing click.

## Workflow

### 1. Check Prerequisites
- Verify `peekaboo --version` or `peekaboo permissions` succeeds.
- List open windows (`peekaboo list windows` or `peekaboo see`) to confirm the target app is visible and not minimized.

### 2. Capture & Inspect
- Capture the screen or specific app window (`peekaboo image --app "<AppName>"` or `peekaboo see --app "<AppName>"`) to obtain element IDs, roles, and bounds.
- Confirm the target window has focus before sending input.

### 3. Execute Approved Action
- Present the target element label/ID and exact action (click, type, hotkey) to the user for approval per tier.
- Execute one action at a time (`peekaboo click`, `peekaboo type`, `peekaboo hotkey`).

### 4. Verify Postcondition
- Re-run `peekaboo see` or `peekaboo image` after a brief settle wait to confirm the expected dialog, field value, or window state appeared.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `peekaboo image`, `peekaboo see`, `peekaboo list` | No approval needed |
| Navigation / focus | Focus window, click menu/tab, scroll | Confirm target element first |
| Content input | Type text or paste into a field | Confirm exact text before typing |
| High-impact | Send, submit, delete, purchase, run commands, sign in | Explicit user approval every time |

- Never type passwords, API keys, OTPs, or payment details; pause and let the user enter them.
- Do not inspect or quote unrelated sensitive windows (password managers, private chats, banking).

## Failure handling
- **`peekaboo` not installed or unsupported OS**: Report clearly and stop; do not attempt workarounds.
- **Missing Screen Recording / Accessibility permission**: Stop and instruct the user to grant permission in System Settings.
- **Element not found / stale ID**: Re-run `peekaboo see` to refresh the tree (max 3 attempts); if still missing, ask the user.
- **System / UAC / permission popup**: Stop immediately and ask the user to handle it.

## Report format
- **Goal**: what was requested
- **Actions taken**: numbered list of `peekaboo` commands and target elements
- **Verified state**: what the post-action capture/tree showed
- **Issues / needs from you**: missing permissions, missing CLI, or pending approvals

## Examples

**Good**
> User: "Capture Safari and click the Reload button."
> `peekaboo permissions` OK -> `peekaboo see --app Safari` locates Reload button element -> confirm click -> `peekaboo click` on element ID -> `peekaboo see --app Safari` confirms page reloaded -> report verified state.

**Bad**
> Blindly clicking guessed screen coordinates without running `peekaboo see`, or reporting success without re-capturing.

## Quick checklist
- [ ] `peekaboo` installed and permissions verified
- [ ] Fresh `see` / `image` capture taken before acting
- [ ] User approved input/high-impact action
- [ ] One action executed, then verified with fresh capture
- [ ] Retry count <= 3
