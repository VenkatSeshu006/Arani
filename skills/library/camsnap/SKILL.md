---
name: camsnap
description: Capture snapshots and inspect RTSP/ONVIF security cameras using the camsnap CLI.
tags: [camera, media, openclaw-compat]
---

# Camsnap

List configured RTSP/ONVIF cameras, inspect camera health, and capture still frames or short clips to an explicit workspace path using the `camsnap` CLI (or `ffmpeg` when RTSP URLs are provided).

## When to use
- Listing configured cameras or checking whether an RTSP/ONVIF stream is reachable.
- Capturing a still snapshot or short diagnostic clip to an explicit workspace path.
- Inspecting stream resolution, codec, or frame rate.

## When NOT to use
- Accessing cameras without explicit user authorization or outside configured/authorized endpoints.
- Continuous 24/7 recording or background surveillance loops unless explicitly requested and bounded.
- Printing or committing RTSP URLs containing embedded `username:password@` credentials.

## Core rules
1. **Verify CLI and config first.** Check `camsnap` availability and configured camera aliases before attempting captures.
2. **Protect stream credentials.** Never print, log, or commit RTSP/ONVIF passwords or credentialed URLs; mask them as `rtsp://***@host/...`.
3. **Write media to explicit workspace paths.** Save snapshots/clips to a clear, user-approved path and report the exact file path and size.
4. **Prefer single snapshots over video clips.** Capture a still frame first unless the user specifically asked for a clip.
5. **Respect privacy.** Do not inspect or describe sensitive personal scenes beyond answering the user's request, and clean up temporary files if requested.
6. **Bounded retries.** Max 3 attempts per camera; stop on auth failures (`401 Unauthorized`) immediately.

## Workflow

### 1. Check Prerequisites & Camera List
- Run `camsnap --help` (or `command -v camsnap` / `ffmpeg -version`) to verify tooling.
- List configured cameras (e.g., `camsnap list` or inspect the configured camera aliases without printing raw credentials).

### 2. Validate Target & Output Path
- Confirm the target camera name/alias and choose an explicit output file path inside the workspace (e.g., `./captures/<camera>_<timestamp>.jpg`).

### 3. Capture & Verify
- Run the snapshot or bounded clip command (e.g., `camsnap snap <camera> --out <path>`).
- Verify the output file exists, is non-empty, and is a valid image/media file (check file size or `ffprobe`).

## Approval & safety
- **Read-only / diagnostic (no approval needed):** Listing configured camera names, checking stream reachability.
- **Capture (confirm camera & output path):** Saving a snapshot or short clip to the workspace.
- **Config / destructive (explicit approval every time):** Adding/modifying camera credentials, deleting captures, or running continuous recordings.
- Never log or echo `rtsp://user:pass@...` strings in chat or files.

## Failure handling
- **`camsnap` not installed:** Report missing `camsnap`; if the user provides an authorized camera alias/endpoint and `ffmpeg` is available, ask before falling back to `ffmpeg`.
- **401 Unauthorized / bad credentials:** Stop immediately (do not retry in a loop, which can lock out cameras) and ask the user to verify credentials.
- **Connection refused / timeout:** Retry at most 3 times; verify network/LAN reachability and report the masked endpoint error.
- **Empty/corrupt output file:** Remove the 0-byte file and report the capture failure.

## Report format
- **Goal**: requested camera inspection or capture
- **Actions taken**: commands run (credentials redacted)
- **Verified state**: output file path, file size, and stream status
- **Issues / needs from you**: offline camera, auth error, or missing CLI

## Examples

**Good**
> User: "Grab a snapshot from the front_door camera."
> Verify `camsnap` → `camsnap list` confirms `front_door` → capture to `captures/front_door.jpg` → verify file exists (`184 KB`) → report path and size without printing RTSP credentials.

**Bad**
> Printing `ffmpeg -i rtsp://admin:Secret123@192.168.1.50/stream1` in chat or retrying a 401 auth error 10 times.

## Quick checklist
- [ ] `camsnap` (or `ffmpeg`) verified
- [ ] Target camera alias confirmed
- [ ] Output written to explicit workspace path
- [ ] No credentials logged or exposed
- [ ] Output file verified non-empty
- [ ] Retries ≤ 3 (0 retries on 401 auth errors)
