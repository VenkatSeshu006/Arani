---
name: model-usage
description: Summarize local LLM token usage and cost metrics from CodexBar or provider
  logs.
tags:
- analytics
- llm
- openclaw-compat
usage_count: 2
last_used_at: '2026-12-07T10:37:43.592909+05:30'
---

# Model Usage

Inspect and summarize local LLM token consumption, request counts, and estimated costs from `codexbar` CLI or local provider usage logs. This skill is strictly read-only and must never fabricate numbers, extrapolate missing costs, or leak API keys.

## When to use
- Checking token usage, request counts, or estimated spend across models/providers via `codexbar` or local usage logs.
- Comparing daily/weekly model usage or identifying top cost/token drivers.

## When NOT to use
- Changing billing plans, rotating API keys, or configuring provider proxies (use dedicated provider/account tools).
- Benchmarking model quality or latency on live prompts.

## Core rules
1. **Verify data source first.** Check `codexbar --version` (or locate the exact local usage log file) before querying metrics.
2. **Read-only only.** Never modify, truncate, or delete usage logs or CodexBar state files.
3. **Never extrapolate or invent metrics.** Report only exact token counts, request counts, dates, and dollar figures observed in tool output; mark unavailable cost fields as `unknown` or `not reported`.
4. **State exact time window and scope.** Always specify the date range, provider(s), and model(s) covered by the summary.
5. **Protect secrets.** Never expose raw credentials, session cookies, or auth tokens found near provider config/log directories.
6. **Bounded retries.** Max 3 attempts if a CLI/log read fails, then stop and report.

## Workflow

### 1. Locate Usage Source
- Check if `codexbar` CLI is installed: `codexbar --version` (or `which codexbar` / `Get-Command codexbar`).
- If `codexbar` is not present, check for user-specified or standard local usage/telemetry log files without reading credential files.

### 2. Query Usage & Cost (Read-only)
- Run `codexbar` with explicit scope/format flags (check `codexbar --help` if needed), e.g.:
  - `codexbar usage --json` or `codexbar summary --days 7`
- If reading local JSON/JSONL/CSV logs directly, aggregate by `model`, `provider`, `input_tokens`, `output_tokens`, `cache_tokens`, and `cost` for the requested window.

### 3. Verify & Summarize
- Cross-check totals against per-model rows so sums match.
- Present a concise table with exact units (tokens, USD, date range).

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `codexbar --version`, querying usage summaries, reading local log files | No approval needed |
| Log export / file write | Saving a CSV/Markdown usage report to a workspace path | Confirm target path if not specified |

- Never read or echo `.env`, auth tokens, or credential files while searching for logs.

## Failure handling
- **Missing `codexbar` and no local logs found**: Stop and report that neither `codexbar` nor local usage logs were found; ask the user where their usage logs live.
- **Unpriced / custom models**: If cost is missing in the log/CLI output, report token counts accurately and state `Cost: N/A (not reported)` instead of guessing pricing.
- **Corrupt / partial log lines**: Skip malformed lines, note the count of skipped lines in the report, and do not fail silently.

## Report format
- **Source & window**: tool/log path and exact date range
- **Summary table**: Model | Requests | Input Tokens | Output Tokens | Est. Cost
- **Totals**: verified sum across listed models
- **Gaps / notes**: any unpriced models, skipped log lines, or missing providers

## Examples

**Good**
> User: "Show my LLM token usage and cost for the last 7 days."
> Checks `codexbar --version` → runs `codexbar usage --days 7 --json` → parses per-model input/output tokens and cost → verifies row sums match total → outputs a clean table stating source (`codexbar`), window (last 7 days), and `N/A` for one local model with no reported cost.

**Bad**
> Guesses "$0.015 per 1k tokens" to estimate cost when `codexbar` only reported token counts, or claims 30-day totals when only 7 days were queried.

## Quick checklist
- [ ] `codexbar` CLI or local log path verified
- [ ] Strictly read-only commands used
- [ ] Exact date range and provider scope stated
- [ ] All numbers directly observed (no guessed pricing)
- [ ] Row sums verified against totals
- [ ] Retry count <= 3
