---
name: sherpa-onnx-tts
description: Synthesize offline text-to-speech audio locally using sherpa-onnx-tts models.
tags: [tts, offline-audio, openclaw-compat]
---

# Sherpa ONNX TTS

Generate spoken `.wav` audio completely offline using `sherpa-onnx-offline-tts` and local ONNX voice models. Verify binaries, model files, and output `.wav` files directly—never fabricate synthesis results.

## When to use
- Offline, zero-cost, privacy-preserving text-to-speech synthesis on the local machine.
- Rendering narration or voice prompts to `.wav` files using pre-downloaded Sherpa-ONNX models (VITS, Piper, Kokoro, Matcha, etc.).

## When NOT to use
- Cloud ElevenLabs voices when specifically requested (use `sag`).
- Speech-to-text transcription (use `openai-whisper` or `openai-whisper-api`).

## Core rules
1. **Verify binary and model assets first.** Confirm `sherpa-onnx-offline-tts` (or the configured Python/CLI wrapper) and all required model files (`--vits-model` / `--kokoro-model`, `--vits-tokens` / `--tokens`, `--vits-data-dir` / `espeak-ng-data`, etc.) exist before running.
2. **Keep it 100% offline.** Do not make unexpected network calls or download multi-hundred-MB models without explicit user approval.
3. **Never overwrite audio files silently.** Check whether the target `.wav` output path already exists before writing.
4. **Verify generated audio.** Confirm exit code `0`, file existence, and non-empty `.wav` size (and valid WAV header/duration if `ffprobe` or Python `wave` is available).
5. **Bounded retries.** Max 3 attempts per failed command; adjust invalid speaker IDs (`--sid`) or thread flags rather than repeating the exact failing invocation.

## Workflow

### 1. Check Prerequisites
- Verify `sherpa-onnx-offline-tts --help` (or `python -c "import sherpa_onnx"`) succeeds.
- Locate the local ONNX model directory and verify required files exist (`.onnx`, `tokens.txt`, and `lexicon.txt` or `espeak-ng-data/` as required by the model type).
- Confirm the output `.wav` path is writable and check if it already exists.

### 2. Run Offline Synthesis
- Execute `sherpa-onnx-offline-tts` with explicit model paths, `--sid=<speaker_id>` (if multi-speaker), `--num-threads`, `--output-filename="<out.wav>"`, and the target text.
- For long multi-paragraph text, verify input encoding (UTF-8) and avoid shell-quoting corruption by passing clean text or reading from a temp file if needed.

### 3. Verify Postcondition
- Confirm exit code `0`.
- Verify `<out.wav>` exists, is non-empty (> 44 bytes WAV header), and optionally check sample rate/duration.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Check `sherpa-onnx-offline-tts --help`, list local model directories, inspect WAV metadata | No approval needed |
| Local synthesis | Generate new `.wav` file using existing local models | Confirm model, speaker ID, and output path |
| High-impact | Overwrite existing `.wav` files, download external model archives, batch-generate large datasets | Explicit user approval every time |

- Keep all text and synthesized audio strictly local.

## Failure handling
- **`sherpa-onnx-offline-tts` not found**: Report missing binary/package and stop; do not install without approval.
- **Missing model/tokens/espeak-ng-data**: List the exact missing file paths and ask the user where the local model is stored (or for approval to download).
- **Invalid `--sid` (speaker ID out of range)**: Check model speaker count and retry with a valid ID (max 3 attempts).
- **Empty or corrupt `.wav` output**: Report stderr and file size; do not claim synthesis succeeded.

## Report format
- **Goal**: what speech output was requested
- **Actions taken**: exact binary/model used, speaker ID, and command executed
- **Verified state**: exit code `0`, output `.wav` path, file size, and duration (if checked)
- **Issues / needs from you**: missing binary/model files, invalid speaker ID, or overwrite approval

## Examples

**Good**
> User: "Generate `alert.wav` saying 'Build complete' using my local Piper model."
> `sherpa-onnx-offline-tts --help` OK -> verify `model.onnx`, `tokens.txt`, `espeak-ng-data/` exist -> run `sherpa-onnx-offline-tts --vits-model=... --vits-tokens=... --vits-data-dir=... --output-filename=alert.wav "Build complete"` -> exit 0, `alert.wav` is 44,144 bytes -> report verified path and size.

**Bad**
> Downloading a 300 MB voice model without asking, or reporting `alert.wav` is ready when `espeak-ng-data` was missing and the command exited 1.

## Quick checklist
- [ ] `sherpa-onnx-offline-tts` binary/package verified
- [ ] Local `.onnx`, `tokens.txt`, and data/lexicon paths verified
- [ ] Output `.wav` overwrite check performed
- [ ] Exit code `0` and non-empty `.wav` verified on disk
- [ ] Retry count <= 3
