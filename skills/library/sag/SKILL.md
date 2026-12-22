---
name: sag
description: Convert text to speech using ElevenLabs voices via the sag CLI.
tags: [tts, audio, openclaw-compat]
---

# Sag

Synthesize spoken audio from text using ElevenLabs models and voices via the `sag` CLI. Verify CLI availability, credentials, and generated audio files directly—never fabricate synthesis results.

## When to use
- Generating high-quality cloud text-to-speech audio (`.mp3`, `.wav`, etc.) with ElevenLabs voices via `sag`.
- Listing available ElevenLabs voices or rendering narrated scripts to disk/playback.

## When NOT to use
- Offline/local TTS with no cloud API calls or cost (use `sherpa-onnx-tts`).
- Speech-to-text transcription (use `openai-whisper` or `openai-whisper-api`).

## Core rules
1. **Verify CLI and key first.** Confirm `sag` is installed and `ELEVENLABS_API_KEY` (or `sag` config) is set before running synthesis.
2. **Gate billed API calls & overwrites.** ElevenLabs synthesis consumes API credits and sends text externally; confirm long scripts, voice/model choices, and output file overwrites with the user.
3. **Never expose secrets.** Never print, log, or echo `ELEVENLABS_API_KEY` in commands or output.
4. **Verify target voice & output.** Check voice ID/name before synthesizing if uncertain, and verify the output audio file exists and is non-empty afterward.
5. **Bounded retries.** Max 3 attempts per failed command; never retry 401/402 quota errors blindly.

## Workflow

### 1. Check Prerequisites
- Verify `sag --help` or `sag --version` succeeds.
- Confirm `ELEVENLABS_API_KEY` is configured (or `sag` has a valid stored config) without printing the key.
- If the requested voice name/ID is unverified, list voices first (`sag voices`).

### 2. Synthesize Audio (After Approval)
- Confirm the text/script, voice, model (if specified), and output path (`-o <file>`) with the user.
- Run `sag` with explicit output path rather than unexpected live speaker playback unless playback was requested.

### 3. Verify Postcondition
- Confirm `sag` exited with code `0`.
- Verify the output audio file exists on disk and has a non-zero byte size (and duration via `ffprobe` if available).

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `sag --version`, `sag voices`, check env var presence | No approval needed |
| External TTS synthesis | Synthesize short text to new file (uses ElevenLabs credits) | Confirm voice, text, and output path |
| High-impact | Long-form batch synthesis (high credit cost), overwrite existing audio files | Explicit user approval every time |

- Do not send confidential credentials or private PII to external TTS APIs.

## Failure handling
- **`sag` CLI not found**: Report that `sag` is missing and stop; do not install binaries without approval.
- **Missing `ELEVENLABS_API_KEY` / 401**: Ask the user to set `ELEVENLABS_API_KEY` or configure `sag`.
- **Quota / rate limit (402 / 429)**: Stop immediately on quota exhaustion; retry transient 429/5xx at most 3 times.
- **Invalid voice ID**: Run `sag voices` once to show valid options and ask the user.

## Report format
- **Goal**: what audio was requested
- **Actions taken**: `sag` command used (voice, model, output path)
- **Verified state**: exit code `0`, output file path, and file size in bytes
- **Issues / needs from you**: missing CLI/API key, quota limits, or pending approvals

## Examples

**Good**
> User: "Render 'Welcome to Arani' to `intro.mp3` using `sag`."
> `sag --version` & `ELEVENLABS_API_KEY` check OK -> `sag voices` confirms voice -> run `sag -o intro.mp3 "Welcome to Arani"` -> exit 0, `intro.mp3` is 18,432 bytes -> report verified path and size.

**Bad**
> Printing `$ELEVENLABS_API_KEY` in command output, or reporting `intro.mp3` was created when `sag` exited with 401.

## Quick checklist
- [ ] `sag` CLI and `ELEVENLABS_API_KEY` verified (key never printed)
- [ ] Voice and output file path confirmed
- [ ] Overwrite check performed on target path
- [ ] Exit code `0` and non-zero output file verified
- [ ] Retry count <= 3
