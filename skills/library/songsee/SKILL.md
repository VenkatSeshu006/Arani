---
name: songsee
description: Generate audio spectrograms and visual waveform/frequency plots using songsee.
tags: [audio, visualization, openclaw-compat]
---

# Songsee

Render spectrograms, waveforms, and frequency-band visualizations from audio files using the `songsee` CLI (and `ffmpeg` when format conversion is needed). Always verify the input audio and output image file before reporting completion.

## When to use
- Generating a spectrogram, mel-spectrogram, waveform, or frequency plot from an audio file (`.mp3`, `.wav`, `.flac`, `.ogg`, `.m4a`).
- Inspecting audio clipping, noise floors, or frequency content visually.

## When NOT to use
- Editing, trimming, or transcoding audio without visualization (use `ffmpeg` directly).
- General data charts or Mermaid diagrams unrelated to audio files (use `visualize`).

## Core rules
1. **Verify binaries and input first.** Confirm `songsee` is on `PATH` and the source audio file exists and is non-empty.
2. **Do not modify source audio.** Treat input audio files as read-only; write outputs to a separate image path (`.png`, `.jpg`, `.svg`).
3. **Decode unsupported formats cleanly.** If `songsee` rejects a container/codec, convert a temporary `.wav` copy via `ffmpeg` in scratch space and clean it up afterward.
4. **Verify output file.** Confirm the generated image exists, is non-empty, and matches the requested dimensions/style.
5. **Bounded retries.** Max 3 attempts per step; never repeat the exact same failing command.

## Workflow

### 1. Preflight
- Check `songsee --help` or `which songsee` / `Get-Command songsee` to confirm installation and supported flags.
- Verify the input audio file path exists and check its format/duration (e.g., `ffprobe -v error -show_format <input>` if available).
- Confirm the output directory exists and the target image path will not unexpectedly overwrite an important file.

### 2. Render Visualization
- Run `songsee` with explicit input, output, and style/palette flags, e.g.:
  - `songsee <input_audio> -o <output_image.png>`
  - Include requested options (width/height, colormap, frequency range, waveform vs spectrogram mode) matching `songsee --help`.
- If `songsee` fails on an exotic codec, decode to a temporary WAV first:
  - `ffmpeg -y -i <input_audio> <scratch>/temp.wav`
  - `songsee <scratch>/temp.wav -o <output_image.png>`

### 3. Verify Output
- Check that `<output_image>` exists and `size > 0` bytes.
- If a temporary WAV was created in scratch, remove it or note its location.

## Approval & safety
- **Read-only / local artifact creation**: inspecting audio metadata and writing a new image to the requested output path require no special approval.
- **Overwrite / delete**: ask before overwriting an existing non-temporary file or deleting user audio files.

## Failure handling
- **`songsee` not found**: report that `songsee` is missing from `PATH` and stop; do not fabricate a spectrogram.
- **Unsupported codec / corrupt audio**: try `ffmpeg` decode to WAV once (up to 3 total attempts); if `ffmpeg` also fails, report the exact stderr error.
- **Empty output image**: check disk space and permissions, retry with explicit `.png` output format, or report failure.

## Report format
- **Input**: audio file path and detected format/duration (if checked)
- **Command**: exact `songsee` (and `ffmpeg`, if used) command run
- **Output**: generated image path and file size
- **Issues**: any missing binary, codec conversion, or errors

## Examples

**Good**
> Verified `songsee` is installed and `track.wav` exists (12.4 MB). Ran `songsee track.wav -o spectrogram.png`. Confirmed `spectrogram.png` was written (418 KB).

**Bad (do not do this)**
> Ran `songsee` without checking if the file existed, ignored a non-zero exit code, and told the user "Spectrogram generated at out.png".

## Quick checklist
- [ ] `songsee` binary verified on `PATH`
- [ ] Input audio file exists and is readable
- [ ] Source audio left unmodified
- [ ] Output image exists and is non-empty
- [ ] Any temporary WAV cleaned up
