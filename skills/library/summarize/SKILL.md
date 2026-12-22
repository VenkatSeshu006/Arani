---
name: summarize
description: Summarize URLs, articles, PDFs, podcasts, and YouTube videos using the summarize CLI.
tags: [summarization, media, openclaw-compat]
---

# Summarize

Extract and summarize web pages, PDFs, podcasts, and YouTube videos using the `summarize` CLI (or local extraction tools when appropriate). Ground every summary strictly in retrieved source content—never invent or extrapolate missing sections.

## When to use
- Summarizing a URL, online article, PDF document, podcast episode, or YouTube video.
- Extracting key takeaways, structured notes, or a requested length/format from external media.

## When NOT to use
- Summarizing local codebase files you can read directly with `read_file`.
- Deep interactive web workflows requiring login or clicking through UI (use browser tools).

## Core rules
1. **Validate target and tool first.** Confirm `summarize` is installed and check that the input URL is well-formed or the local file exists.
2. **Ground strictly in extracted text.** Only report facts, quotes, and sections present in the retrieved output; mark truncated or missing parts explicitly.
3. **Never fabricate transcripts.** If a video/podcast has no captions/transcript or a URL is paywalled/blocked, report the block.
4. **Protect credentials.** Never print provider API keys (`OPENAI_API_KEY`, `GEMINI_API_KEY`, etc.) from environment or config.
5. **Bounded retries.** Max 3 attempts (e.g., adjusting `--length` or extractor flags if needed); do not loop on blocked URLs.

## Workflow

### 1. Preflight
- Verify `summarize --help` / `which summarize` to confirm CLI availability and supported flags.
- Validate the input: confirm local file paths exist (`.pdf`, `.txt`, `.md`) or URLs use `http://`/`https://`.
- Check that required model/provider env vars are configured if `summarize` calls an external LLM.

### 2. Run Extraction & Summarization
- Execute `summarize <url_or_path>` with the user's requested constraints (e.g., `--length short|medium|long`, `--extract-only`, or model flag supported by `summarize --help`).
- For large documents, capture output cleanly without truncating key sections silently.

### 3. Verify & Present
- Check exit code and ensure the output actually reflects the target source (not a cookie banner, 403 page, or empty transcript).
- Present the structured summary with source attribution.

## Approval & safety
- **Read-only**: fetching public URLs or reading local files to summarize requires no approval.
- **Privacy**: do not send private/sensitive local documents to external LLM endpoints without user awareness if `summarize` uses a remote provider.
- **Anti-bot / paywall**: never attempt to bypass paywalls, CAPTCHAs, or login walls.

## Failure handling
- **`summarize` not installed**: report the missing binary and offer to read local text files directly if applicable.
- **403 / paywall / CAPTCHA / missing transcript**: report the exact block or empty extraction and stop.
- **Missing API key**: state which provider env var `summarize` requires without printing any existing key values.

## Report format
- **Source**: URL or file path
- **Method**: `summarize` command/flags used
- **Summary**: concise, structured takeaways grounded in the extracted content
- **Limitations**: paywall, truncation, or missing transcript notes if any

## Examples

**Good**
> Verified `summarize` CLI and `report.pdf` (1.2 MB). Ran `summarize report.pdf --length medium`. Verified output covered all 4 sections of the PDF and presented bulleted takeaways.

**Bad (do not do this)**
> `summarize` returned a 403 Cloudflare block, so the agent guessed the article's contents from its URL slug and presented it as a summary.

## Quick checklist
- [ ] `summarize` CLI verified
- [ ] Input URL or local file validated
- [ ] Output checked against real extracted content (not a 403/cookie wall)
- [ ] No fabricated details or exposed API keys
