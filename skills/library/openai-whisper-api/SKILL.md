---
name: openai-whisper-api
description: Transcribe and translate audio files via the OpenAI Audio Transcription REST API.
tags: [audio, openai, openclaw-compat]
---

# OpenAI Whisper API

Transcribe or translate audio files remotely using OpenAI's `/v1/audio/transcriptions` or `/v1/audio/translations` REST endpoints. Verify credentials, file constraints, and API responses directly—never fabricate transcript output.

## When to use
- Transcribing or translating audio files via OpenAI's hosted API (`whisper-1`, `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`).
- Fast cloud transcription when local `whisper` / GPU is unavailable or undesired.

## When NOT to use
- Offline/private audio that must not leave the local machine (use `openai-whisper`).
- Text-to-speech generation (use `sag` or `sherpa-onnx-tts`).

## Core rules
1. **Verify credentials and file constraints first.** Confirm `OPENAI_API_KEY` (or `/connect openai`) is configured and the audio file is a supported format (`flac`, `mp3`, `mp4`, `mpeg`, `mpga`, `m4a`, `ogg`, `wav`, `webm`) within the 25 MB API limit.
2. **Gate external uploads.** Sending local audio to an external API incurs cost and transmits audio data externally—confirm with the user if not already explicitly requested for that file.
3. **Never expose secrets.** Never echo, print, or log `OPENAI_API_KEY` in commands, files, or replies.
4. **Never fabricate transcripts.** Report only text/JSON actually returned by the API.
5. **Save outputs safely.** Check before overwriting an existing transcript file on disk.
6. **Bounded retries.** Max 3 attempts per failed request; do not retry 400/401/413 errors without changing the input or auth.

## Workflow

### 1. Check Prerequisites
- Verify `OPENAI_API_KEY` is present in the environment (or connect via `/connect openai`).
- Check that the audio file exists, check its size in bytes (must be <= 25 MB = 26,214,400 bytes for direct upload), and check its extension.
- If the file exceeds 25 MB, ask the user before splitting or re-encoding it with `ffmpeg`.

### 2. Submit API Request
- Choose endpoint:
  - Transcription: `https://api.openai.com/v1/audio/transcriptions`
  - Translation to English: `https://api.openai.com/v1/audio/translations`
- Call via `curl` (multipart form `-F file=@... -F model=whisper-1 -F response_format=json`) or Python `openai` SDK / `httpx`.
- Pass optional `language` or `prompt` only when provided or helpful for domain terms.

### 3. Verify & Save Postcondition
- Check HTTP status `200` and confirm the response JSON/text contains the expected `text` (or `srt`/`vtt`) payload.
- If writing the transcript to a file, verify the output file exists and is non-empty.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Check file size/format, verify env var presence (boolean only) | No approval needed |
| External API call | Upload audio file to OpenAI API (incurs cost, leaves machine) | Confirm file and model if not already explicitly instructed |
| High-impact | Overwrite existing transcript files, split/re-encode original media | Explicit user approval every time |

- Never log or paste `OPENAI_API_KEY` into output or saved files.

## Failure handling
- **Missing `OPENAI_API_KEY` / 401 Unauthorized**: Stop and ask the user to configure `OPENAI_API_KEY` or run `/connect openai`.
- **413 Payload Too Large (> 25 MB)**: Do not retry as-is. Report the file size and ask if the user wants to split/compress it with `ffmpeg` or use local `openai-whisper`.
- **429 Rate Limit / 5xx Server Error**: Retry up to 3 times with backoff.
- **Network / Sandbox block**: Report the connection failure clearly; do not bypass network restrictions.

## Report format
- **Goal**: what was requested
- **Actions taken**: endpoint, model, response format, and output file path (if saved)
- **Verified state**: HTTP 200 status, character/line count, and verified excerpt
- **Issues / needs from you**: missing API key, file > 25 MB, or network/sandbox block

## Examples

**Good**
> User: "Transcribe `interview.mp3` via OpenAI API to `interview.txt`."
> Verify `OPENAI_API_KEY` is set → `interview.mp3` is 4.2 MB (under 25 MB) → `curl` POST to `/v1/audio/transcriptions` with `model=whisper-1` → HTTP 200 → save to `interview.txt` → verify file non-empty → report path and brief excerpt.

**Bad**
> Uploading a 60 MB `.wav` without checking file size, printing `$OPENAI_API_KEY` in debug logs, or inventing a transcript on 401.

## Quick checklist
- [ ] `OPENAI_API_KEY` availability verified (value never printed)
- [ ] Audio file format and <= 25 MB size verified
- [ ] Endpoint (`transcriptions` vs `translations`) and model confirmed
- [ ] HTTP 200 and non-empty transcript verified
- [ ] Retry count <= 3
