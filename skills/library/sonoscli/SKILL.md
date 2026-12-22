---
name: sonoscli
description: Discover and control Sonos speakers, playback, groups, and volume via sonoscli.
tags: [sonos, audio, openclaw-compat]
---

# SonosCLI

Discover Sonos speakers on the local network and inspect or control playback, volume, and speaker groups using `sonos` / `sonoscli`. Read speaker state before mutating playback or volume, and verify the resulting state after every change.

## When to use
- Discovering Sonos rooms/speakers on the LAN and checking current track, volume, or group state.
- Controlling playback (play, pause, next, previous), adjusting volume, or grouping/ungrouping Sonos rooms.

## When NOT to use
- Controlling Spotify directly across non-Sonos devices (use `spotify-player`).
- Playing local audio files on the host machine's built-in speakers.

## Core rules
1. **LAN reachability required.** Sonos control only works when the host is on the same local network as the Sonos speakers.
2. **Inspect before mutating.** List speakers/groups and check current volume/playback state before changing anything.
3. **Guard volume changes.** Never jump volume to high levels unexpectedly; state the current and target volume clearly.
4. **Verify post-action state.** Confirm the speaker's reported state reflects the requested change.
5. **Bounded retries.** Max 3 discovery or command attempts; if mDNS/SSDP discovery fails on the network, report the block.

## Workflow

### 1. Discover & Inspect (Read-only)
- Verify `sonos` / `sonoscli` is installed (`sonos --help` or `which sonos`).
- Discover speakers on the LAN (e.g., `sonos discover` or `sonos list`).
- Inspect the target speaker or coordinator state (playback status, current track, volume, mute, group members).

### 2. Execute Approved Control Action
- **Playback**: run play/pause/next/prev on the resolved speaker or group coordinator.
- **Volume**: set or adjust volume within safe bounds; confirm before large volume increases (> 50% or +20% jump).
- **Grouping**: join or unjoin rooms using the exact discovered speaker names/UUIDs.

### 3. Verify State
- Re-query the speaker status after the command and confirm the expected track/play-state/volume/group membership.

## Approval & safety
- **Read-only**: `discover`, `list`, `status`, `volume` read require no approval.
- **Low-impact / reversible**: play/pause/skip or small volume adjustments requested explicitly by the user.
- **Confirmation needed**: large volume jumps, grouping all speakers (party mode), or stopping active playback in shared rooms if ambiguous.

## Failure handling
- **CLI missing**: report that `sonoscli` (`sonos`) is not installed and stop.
- **No speakers found**: verify LAN/Wi-Fi connectivity or subnet isolation (VLAN/VPN); retry discovery up to 3 times, then report.
- **Speaker is a group member (not coordinator)**: target the group coordinator or ungroup first as required by Sonos.

## Report format
- **Target speaker(s)**: room name(s) / IP
- **Action**: command executed
- **Verified state**: playback status, track/source, volume, group membership
- **Issues**: discovery timeouts or network blocks

## Examples

**Good**
> Ran `sonos discover` → found `Living Room` (192.168.1.42, paused, vol 25). User asked to set volume to 30 and resume. Executed volume=30 and play; re-checked status: `Living Room` playing at volume 30.

**Bad (do not do this)**
> Guessed room name "Kitchen", set volume to 90 without checking current state, and reported success despite a discovery timeout.

## Quick checklist
- [ ] `sonos` / `sonoscli` installed
- [ ] Speakers discovered on LAN
- [ ] Current state inspected before mutation
- [ ] Safe volume bounds respected
- [ ] Post-action state verified
