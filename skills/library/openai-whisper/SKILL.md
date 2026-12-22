---
name: openai-whisper
description: Transcribe and translate audio or video files locally using the OpenAI Whisper CLI.
tags: [audio, transcription, openclaw-compat]
---

# OpenAI Whisper

Transcribe and translate local audio or video files using the `whisper` CLI and `ffmpeg`. Verify binaries, input files, and generated transcript files directly—never invent transcript text.

## When to use
- Local speech-to-text transcription of audio or video files (`.mp3`, `.wav`, `.m4a`, `.mp4`, `.mkv`, etc.) without sending media to a cloud API.
- Translating non-English speech to English locally (`--task translate`).
- Generating `.txt`, `.srt`, `.vtt`, `.tsv`, or `.json` subtitle/transcript files on disk.

## When NOT to use
- Cloud transcription when the user explicitly requests OpenAI's hosted API or lacks local GPU/CPU capacity for `whisper` (use `openai-whisper-api`).
- Text-to-speech synthesis (use `sag` or `sherpa-onnx-tts`).

## Core rules
1. **Verify tools and input first.** Confirm `whisper` and `ffmpeg` are on `PATH` and the input media file exists before running transcription.
2. **Choose appropriate model & flags.** Match model size (`tiny`, `base`, `small`, `medium`, `large`, `turbo`) to user needs and hardware; default to explicit `--output_dir` and `--output_format` so outputs land predictably.
3. **Never overwrite transcripts silently.** Check if the target output file already exists before writing.
4. **Never fabricate transcript content.** Only quote or summarize text actually present in the generated output file or stdout.
5. **Respect privacy.** Audio recordings may contain confidential meetings or personal data; keep outputs local and do not upload them.
6. **Bounded retries.** Max 3 attempts per step; if `ffmpeg` or CUDA fails, adjust flags (e.g., `--device cpu`) rather than repeating the identical failing command.

## Workflow

### 1. Check Prerequisites
- Verify `whisper --help` (or `python -m whisper --help`) and `ffmpeg -version` succeed.
- Confirm the input file path exists, is non-empty, and is readable.
- Check available compute (`cuda` vs `cpu`) if running larger models.

### 2. Run Transcription or Translation
- Confirm output directory and overwrite behavior if an existing transcript file is present.
- Execute `whisper "<input_file>" --model <model> --task <transcribe|translate> --output_format <txt|srt|vtt|json|all> --output_dir "<dir>"` (add `--language <code>` if known, or `--fp16 False` on CPU).
- For long files, run with an appropriate timeout or background task notification so it does not truncate prematurely.

### 3. Verify Postcondition
- Confirm the `whisper` process exited with code `0`.
- Verify the expected output file(s) exist on disk, are non-empty, and read the first/relevant lines to confirm valid transcript content.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Check `whisper`/`ffmpeg` versions, inspect media metadata (`ffprobe`), read existing transcript | No approval needed |
| Local compute / write | Run `whisper` to create new transcript files in a working/output directory | Confirm model/output path if large model download or long runtime is expected |
| High-impact | Overwrite existing transcript files, batch-process large directories, delete source media | Explicit user approval every time |

- Never upload local audio files to external services when using this local skill.

## Failure handling
- **`whisper` or `ffmpeg` not found**: Report which binary is missing and stop; do not install packages or modify system PATH without user approval.
- **CUDA / FP16 error on CPU**: Re-run with `--device cpu --fp16 False` (counts toward max 3 attempts).
- **Corrupted or unsupported media**: Run `ffprobe` once to inspect streams; if unreadable, report the exact error.
- **Model download blocked (offline/firewall)**: Report that the requested model weights are not cached locally and cannot be downloaded.

## Report format
- **Goal**: what was requested
- **Actions taken**: command executed (model, task, language, output format)
- **Verified state**: exit code, output file path(s), file size, and brief verified excerpt
- **Issues / needs from you**: missing `whisper`/`ffmpeg`, hardware limits, or pending approvals

## Examples

**Good**
> User: "Transcribe `meeting.m4a` to SRT using the small model."
> `whisper --help` & `ffmpeg -version` OK → `meeting.m4a` exists → run `whisper "meeting.m4a" --model small --output_format srt --output_dir "."` → exit 0 → verify `meeting.srt` exists and contains timestamped cues → report path and verified snippet.

**Bad**
> Running `whisper` without checking `ffmpeg`, or summarizing what the meeting "probably said" when `whisper` exited non-zero.

## Quick checklist
- [ ] `whisper` and `ffmpeg` availability verified
- [ ] Input media file existence confirmed
- [ ] Output directory and overwrite safety checked
- [ ] Exit code `0` and non-empty output file verified on disk
- [ ] Retry count <= 3
