---
name: spotify-player
description: Control Spotify playback, search tracks/playlists, and manage queues via spotify_player.
tags: [spotify, music, openclaw-compat]
---

# Spotify Player

Search Spotify catalogs and control playback, active devices, volume, and queues using `spotify_player` (or `spogo` if configured). Always verify authentication and active device state before reporting playback changes.

## When to use
- Searching Spotify tracks, albums, artists, or playlists.
- Checking currently playing track/device state or controlling playback (play, pause, next, previous, volume, queue).

## When NOT to use
- Multi-room Sonos speaker grouping or non-Spotify Sonos inputs (use `sonoscli`).
- Generating audio spectrograms from local files (use `songsee`).

## Core rules
1. **Verify CLI and auth first.** Confirm `spotify_player` (or `spogo`) is installed and authenticated before running playback commands.
2. **Check active device.** Spotify playback commands fail or target the wrong speaker if no active Connect device is selected.
3. **Never expose credentials.** Do not print OAuth tokens, client secrets, or `spotify_player` config credentials in output.
4. **Verify post-action state.** Query current playback state after play/pause/skip/queue actions to confirm they took effect.
5. **Bounded retries.** Max 3 attempts per step; stop and report if auth expired or no active device exists.

## Workflow

### 1. Preflight & Device Check
- Check `spotify_player --help` (or `spogo --help`) to verify the installed CLI and exact subcommands.
- Run a read-only playback/device check (e.g., `spotify_player get key playback` or `spotify_player playback status` per CLI version) to confirm auth and active device.

### 2. Search or Control Playback
- **Search**: query tracks/playlists/albums and present matching URIs/titles clearly.
- **Playback / Queue**: execute the requested play, pause, skip, volume, or queue command targeting the confirmed track/URI and device.

### 3. Verify Playback State
- Re-query playback state after the command and confirm the expected track, play/pause status, or volume.

## Approval & safety
- **Read-only**: searching catalog, listing devices, and reading current playback require no approval.
- **Playback / queue mutations**: proceed when explicitly requested by the user; ask before clearing a user's queue, modifying saved playlists/library, or jumping volume above 70%.
- **Auth**: if OAuth login is required, instruct the user to authenticate `spotify_player` directly rather than handling passwords.

## Failure handling
- **CLI missing**: report that `spotify_player` (and `spogo`) are not installed and stop.
- **Auth expired / Premium required**: report the exact auth/API error; do not retry blindly.
- **No active device**: list available devices if any, or ask the user to open Spotify on a target device first (max 3 attempts).

## Report format
- **Action**: search or playback command executed
- **Device**: active Spotify Connect device name
- **Verified state**: track, artist, play/pause status, volume
- **Issues**: auth, device, or API errors if any

## Examples

**Good**
> Checked `spotify_player` auth and active device (`Desk PC`). Searched `"Kind of Blue"`, started playback, and re-checked playback state: playing `"So What"` by Miles Davis on `Desk PC`.

**Bad (do not do this)**
> Assumed Spotify was open, ran a guessed CLI flag that returned "no active device", and told the user "Now playing!".

## Quick checklist
- [ ] `spotify_player` / `spogo` binary verified
- [ ] Authentication and active device confirmed
- [ ] Exact track/URI or command verified
- [ ] Post-action playback state checked
- [ ] No tokens or secrets printed
