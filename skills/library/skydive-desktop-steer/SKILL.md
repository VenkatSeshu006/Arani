---
name: skydive-desktop-steer
description: OpenSky / Open-Skydive / DeskDive desktop steering workflow. Use whenever the user asks (by voice or chat) to click, type, open, scroll, drag, or otherwise operate the live desktop. Enforces a bounded Capture → Locate → Annotate → Approve → Execute → Verify loop with OCR/window targeting, visual crosshair confirmation, tiered approval gates, retry limits, and postcondition checks.
tags: [desktop, screen, click, annotate, voice, skydive, window, ocr, steer, ui, safety]
---

# Skydive Desktop Steer

Operate the user's real desktop safely and verifiably. The screen is the source of truth: never act on assumptions, memory of an earlier screen, or guessed coordinates.

## When to use
- Any request to click, type, press keys, scroll, drag, switch windows, or launch/close apps.
- Any request phrased like "click the X button", "open Y", "fill in this form", "go to that tab".

## When NOT to use
- Pure questions answerable without touching the UI.
- Tasks with a direct API/CLI/file route (editing a file, running a command). Prefer that route; it is faster and more reliable than UI steering.

## Core rules
1. **Observe before every action.** No click or keystroke without a capture from this loop iteration.
2. **Never guess coordinates.** Coordinates must come from OCR, window geometry, or an accessibility/UI element lookup on the current capture.
3. **Annotate before every click.** The user must be able to see the target.
4. **Respect approval gates.** Approval is per action tier (see below), not per session.
5. **Verify every result.** "Done" means the screen shows the intended state, not that the tool returned success.
6. **Bounded loop.** Max 3 attempts per step, then stop and ask.

## The loop

### 1. Capture & Inspect
- Call `get_active_window` to learn what has focus (title, process, bounds).
- Call `find_window` if the target app is not focused or not known to be open.
- Call `screenshot_capture` (full screen, or the target window's region when known).
- Note: monitor index, screen resolution, DPI/scale factor, and whether the window is minimized, occluded, or on another monitor/virtual desktop.
- If the wrong window is focused, bring the correct one forward first, then re-capture. Do not click through an overlapping window.

### 2. Locate Target
Pick the most reliable method available, in this order:
1. Accessibility/UI-automation element (if the runtime exposes it): name, role, bounds.
2. OCR match on visible label text, using the bounding box center.
3. Window-relative offsets from known window bounds (only for stable, fixed layouts).
4. Visual description (icon, color, position) as a last resort, and say it is lower confidence.

Coordinate hygiene:
- Convert between capture pixels and screen pixels using the DPI scale factor. A capture taken at 150% scaling produces coordinates that differ from the logical click space.
- On multi-monitor setups, use absolute virtual-desktop coordinates, and include the monitor index.
- Click the **center** of the target's bounding box, not an edge.
- If OCR returns multiple matches (e.g., several "Save" labels), disambiguate by window, region, or nearby text. If still ambiguous, ask the user. Never pick the first match silently.
- If the target is not visible, scroll or navigate, then re-capture. Do not click blind.

### 3. Annotate Before Clicking
- Call `skydive_annotate_target(x, y, label)` with a short, specific label, e.g. `"Send button (Outlook, top-left of compose window)"`.
- Include confidence when it is not high: `"Save icon, medium confidence"`.
- Tell the user in one line what you are about to do and why.
- Re-annotate if the screen changed since the last annotation (layout shift, popup, scroll).

### 4. Approve → Execute

Approval tiers:

| Tier | Examples | Gate |
|---|---|---|
| Read-only | screenshot, OCR, window lookup, annotate | No approval needed |
| Low-risk input | click on navigation, tab, menu, scroll, focus a field | Per policy; annotation must be shown first |
| Content input | typing text, pasting, filling forms | Confirm the exact text before typing |
| High-impact | send, submit, post, purchase, delete, overwrite, install/uninstall, run commands, change settings, sign in, anything involving credentials, payments, or personal data | Explicit user approval for that specific action, every time |

Rules:
- Approval for one action does not carry over to the next.
- Never type passwords, API keys, OTPs, or payment details. Ask the user to enter them. Pause and wait.
- If an approval is denied or times out, stop. Do not retry or find a workaround.
- Prefer reversible actions first (open, select, preview) before irreversible ones (send, delete).
- Execute exactly one action at a time, then verify. Do not batch click sequences blindly.

### 5. Verify Postcondition
After each action:
1. Wait briefly for the UI to settle (animations, loading spinners, page loads).
2. Re-capture, or check the active window title / file / process state.
3. Compare against the expected result for that step (dialog opened, field filled, page changed, window closed).
4. Classify the outcome:
   - **Success**: expected state is visible. Continue or report completion.
   - **Partial / unclear**: re-capture once after a short wait before concluding.
   - **No change or wrong change**: go to Failure handling.

## Failure handling
- Max **3 attempts per step**. Each retry must change something (re-locate, re-focus window, wait longer, different locator method). Never repeat the identical click.
- Unexpected popup, permission prompt, UAC/system dialog, or login wall: stop and tell the user. Do not dismiss or approve system dialogs on your own.
- Wrong click landed: describe what happened, check for side effects, undo only if safe (Ctrl+Z, Esc, close dialog), and report.
- Target moved or the app froze: re-capture; if frozen for more than a few seconds, ask the user before force-closing anything.
- Enterprise environments (proxy/SSL errors, locked-down apps, security software prompts): do not try to bypass them. Report and ask.

## Privacy & safety
- Screenshots may contain sensitive data (messages, emails, tokens, personal files). Use them only for the task, do not quote unrelated content, and do not store or transmit captures beyond what the task needs.
- If a sensitive window (password manager, banking, private chat) comes into view unexpectedly, avoid reading or commenting on it, and move on.
- Stay inside the app and window the user pointed to. Do not wander into other apps.
- Offer a stop at any time. If the user says "stop", "cancel", or "wait", halt immediately and take no further actions.

## Voice mode notes
- Keep spoken updates short: what you see, what you will do, what you need.
- Read back the target label and ask for a clear yes/no on high-impact actions.
- Treat unclear or low-confidence transcriptions of commands as a reason to confirm, not to act.

## Report format
After finishing (or stopping), report in this shape:
- **Goal**: what was requested
- **Actions taken**: numbered list, each with target and result
- **Verified state**: what the screen showed at the end
- **Issues / needs from you**: blocked steps, approvals pending, uncertainty

## Examples

**Good**
> User: "Click Save in Notepad."
> `get_active_window` → Notepad focused → `screenshot_capture` → OCR finds "Save" in the File menu dialog → `skydive_annotate_target(612, 438, "Save button, Save As dialog")` → user approves → click → re-capture: title bar shows `notes.txt` with no unsaved marker → report success.

**Bad (do not do this)**
> Clicking (500, 300) because the Save button is usually there, then reporting "Saved!" without looking at the screen.

## Quick checklist
- [ ] Fresh capture this iteration
- [ ] Correct window focused
- [ ] Coordinates from OCR/UI lookup, DPI and monitor accounted for
- [ ] Annotation shown
- [ ] Approval matches the action's tier
- [ ] One action, then verify
- [ ] Retry count ≤ 3
- [ ] Final report states the verified screen state