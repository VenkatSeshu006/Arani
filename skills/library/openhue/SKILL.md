---
name: openhue
description: Control Philips Hue lights, rooms, scenes, and brightness using the openhue CLI.
tags: [smarthome, lighting, openclaw-compat]
---

# OpenHue

Discover and control Philips Hue bridges, lights, rooms, and scenes using the `openhue` CLI. Treat live bridge queries as the source of truth—never guess light IDs, room names, or current states.

## When to use
- Listing Hue lights, rooms, zones, or scenes and checking their current on/off, brightness, or color state.
- Turning lights/rooms on or off, adjusting brightness/color/temperature, or activating scenes via `openhue`.

## When NOT to use
- Non-Hue smart home devices (Matter, HomeKit, Zigbee without Hue Bridge).
- Requests when `openhue` is not installed or no Hue Bridge is reachable on the local network.

## Core rules
1. **Verify CLI and bridge pairing first.** Confirm `openhue` is installed and paired before attempting state changes.
2. **Inspect targets before mutating.** List lights, rooms, or scenes first to obtain exact names/UUIDs—never guess resource names.
3. **Gate physical-world changes.** Reading light/room/scene status is free; changing lights, activating scenes, or altering bridge config requires user confirmation of the target and action.
4. **Verify after every change.** Re-query the target light or room state after executing a change to confirm the bridge applied it.
5. **Bounded retries.** Max 3 attempts per failed command; never press or bypass bridge pairing buttons autonomously.

## Workflow

### 1. Check Prerequisites
- Verify `openhue --help` or `openhue version` succeeds.
- Run a read-only check (`openhue get light` or `openhue get room`) to confirm the CLI is configured and can reach the Hue Bridge.

### 2. Discover & Read
- List lights: `openhue get light`
- List rooms/zones: `openhue get room`
- List scenes: `openhue get scene`
- Inspect a specific target by name or ID before modifying it.

### 3. Execute State Change (After Approval)
- Confirm the exact target (light, room, or scene) and change (on/off, `--brightness`, `--temperature`, `--rgb`/`--color`) with the user.
- Examples:
  - `openhue set light "<name>" --on --brightness 60`
  - `openhue set room "<name>" --off`
  - `openhue set scene "<name>"`

### 4. Verify Postcondition
- Re-run `openhue get light "<name>"` or `openhue get room "<name>"` to confirm the reported on/off state and brightness match the request.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `openhue get light`, `openhue get room`, `openhue get scene` | No approval needed |
| Physical state change | Turn lights/rooms on or off, set brightness/color, activate scene | Confirm target and settings with user |
| High-impact | Whole-home off (`all`), bridge pairing (`openhue setup`), deleting/modifying scenes | Explicit user approval every time |

- Never print or expose Hue Bridge application keys (`~/.openhue/config.yaml`) in output.

## Failure handling
- **`openhue` not installed**: Report that `openhue` CLI is missing and stop.
- **Bridge unreachable / not paired**: Report the connection/pairing error and ask the user to ensure they are on the same LAN and run `openhue setup` (requires physical Hue Bridge button press).
- **Ambiguous light/room name**: List matching names from `openhue get` and ask the user to clarify.
- **Transient timeout**: Retry up to 3 times; if still unreachable, report the exact CLI error.

## Report format
- **Goal**: what was requested
- **Actions taken**: numbered list of `openhue` commands executed
- **Verified state**: confirmed light/room/scene state from post-change `openhue get`
- **Issues / needs from you**: missing CLI, bridge pairing needed, or ambiguous targets

## Examples

**Good**
> User: "Dim the Living Room lights to 30%."
> `openhue get room` confirms `"Living Room"` exists → confirm change with user → `openhue set room "Living Room" --on --brightness 30` → `openhue get room "Living Room"` confirms `on: true, brightness: 30` → report verified state.

**Bad**
> Running `openhue set room "Lounge" --brightness 30` without checking room names, or reporting "Done" without verifying the post-change state.

## Quick checklist
- [ ] `openhue` CLI and bridge connectivity verified
- [ ] Exact light/room/scene name verified via `openhue get`
- [ ] User approved physical lighting change
- [ ] Post-change state verified via `openhue get`
- [ ] Retry count <= 3
