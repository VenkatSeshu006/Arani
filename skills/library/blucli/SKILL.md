---
name: blucli
description: Control BluOS network audio players for playback, grouping, and volume via blucli.
tags: [audio, cli, openclaw-compat]
---

# BluCLI

Discover BluOS network audio players on the local network and control playback, volume, presets, and speaker groups using the `blucli` CLI.

## When to use
- Discovering BluOS players on the LAN or checking current playback status, track, and volume.
- Playing, pausing, skipping, selecting a preset/input, or adjusting volume on a named player.
- Grouping or ungrouping BluOS speakers when requested.

## When NOT to use
- Non-BluOS audio devices (Sonos, AirPlay-only, Bluetooth, or OS system volume).
- Remote networks where mDNS/LAN discovery to the BluOS player is unreachable.
- Changing high volume levels blindly without checking the current volume first.

## Core rules
1. **Verify CLI and network reachability first.** Confirm `blucli` is installed and discoverable players respond before issuing playback commands.
2. **Identify the exact target player.** Never send play/volume commands to an arbitrary player if multiple rooms exist; disambiguate by player name or IP.
3. **Check current volume before raising it.** Cap or confirm large volume jumps (e.g., > 50% or > +15% step) to avoid blasting speakers.
4. **Verify state after every control action.** Re-query player status to confirm playback, mute, or group state actually changed.
5. **Gate disruptive actions.** Ungrouping active rooms, switching inputs during playback, or setting high volume requires confirmation if ambiguous.
6. **Bounded retries.** Max 3 attempts per step; stop if the player is offline or unreachable.

## Workflow

### 1. Discover & Inspect Players
- Check `blucli --help` (or `command -v blucli`) to verify the binary and exact subcommands.
- Run player discovery/status (e.g., `blucli status` or `blucli players`) to list reachable speakers, IPs, current volume, and playback state.

### 2. Confirm Target & Parameters
- Match the user's requested room/speaker name to a discovered player.
- If volume increase is requested, note the current level and confirm if the target level is high.

### 3. Execute Playback / Group Action
- Run the scoped `blucli` command targeting the specific player/IP (play, pause, next, volume, preset, or group/ungroup).

### 4. Verify Postcondition
- Re-run `blucli status` on the target player to confirm the updated playback state, track, volume, or group membership.

## Approval & safety
- **Read-only (no approval needed):** Discovering players, checking status, listing presets.
- **Low-risk control (confirm target player if multiple):** Play/pause/skip, small volume adjustments, mute/unmute.
- **High-impact / disruptive (confirm first):** Setting volume > 60%, grouping/ungrouping multiple rooms, or interrupting an actively playing room.

## Failure handling
- **`blucli` not installed:** Report the missing CLI and stop.
- **No players discovered:** Check whether the host is on the same LAN/VLAN (or sandbox network restriction) and ask the user for the player IP or to run outside restricted networking if needed.
- **Player timeout / offline:** Retry at most 3 times; if still unreachable, report the player IP/name as offline.

## Report format
- **Goal**: requested audio/player action
- **Actions taken**: `blucli` commands executed and target player
- **Verified state**: confirmed playback state, track/preset, volume, or group status
- **Issues / needs from you**: offline player, missing CLI, or room disambiguation

## Examples

**Good**
> User: "Pause the Living Room speaker and set volume to 25%."
> Run `blucli players` → confirm `Living Room` (`192.168.1.42`) → pause playback and set volume to 25 → run `blucli status` → report `Living Room` is paused at volume 25.

**Bad**
> Sending `volume 90` to the first player found without checking which room it is or verifying the resulting state.

## Quick checklist
- [ ] `blucli` binary verified
- [ ] Target player disambiguated by name/IP
- [ ] Current volume checked before adjustments
- [ ] Postcondition verified via `blucli status`
- [ ] Retries ≤ 3
