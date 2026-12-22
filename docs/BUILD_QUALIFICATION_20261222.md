# Arani build qualification, 22 December 2026

Use supervised operation for consequential tasks. The desktop build and bounded workflows passed. General unattended use remains unqualified.

## Local inference

Foundry ran 1200 consecutive short prompts on `qwen2.5-coder-3b-instruct-generic-gpu:2` with 0 request errors in 343.068 seconds of generation calls. Median latency was 0.273 seconds and p95 was 0.464 seconds. Exact matches were 702 / 1200. The benchmark exited nonzero because it requires every answer to match.

| Probe | Exact matches |
|---|---:|
| copy | 238 / 240 |
| code | 14 / 240 |
| analysis | 203 / 240 |
| planning | 240 / 240 |
| extraction | 7 / 240 |

These synthetic model-only probes cover copying, Python modulo expressions, means, dependency order and extracting the final identifier. They do not measure the full agent or long contexts. Strict matching can penalize formatting. The earlier interrupted runs are excluded. Reproduce with `python -m tests.acceptance.local_soak --mixed --count 1200 --output results/reliability/mixed-v2-1200.json`. Add `--resume` only for the same suite and model. Evidence is local under `results/reliability`.

## Coding and planning

Independent example assertions now replace redundant requests for model-written tests where available. Both prompt variants passed real pytest in temporary workspaces. Fibonacci took 76.37 seconds with the earlier prompt and 53.26 seconds with the revised prompt. Binary search took 25.49 and 37.50 seconds respectively. Each ran once per variant while other tests ran. These results do not establish a general latency gain.

Explicit ordered checks preserve prerequisites. An unsuccessful or unverified specialist blocks dependent work. The new workflow for requests such as `Analyze Kiln.xlsx and create a report and slides` uses the data, writing and verification agents with structured tools. It requires write approval and generates Kiln_summary.docx and Kiln_summary.pptx. It checks document content, layout, slide count, chart series and values. This shortcut covers one complete sheet or CSV with 1 to 12 numeric columns. Excel formulas use stored values. It does not replace domain-specific analysis.

## Harness2

| Paired group | Unguided | Guided | Regressions |
|---|---:|---:|---:|
| Original variations | 7 / 12 | 7 / 12 | 1 |
| Repeated failures | 0 / 5 | 1 / 5 | 0 |
| Unseen variations | 6 / 12 | 8 / 12 | 0 |

The repeated group was selected by running unguided cases first. The unseen prompts varied inputs in the same two task families. These trials measure retrieval of seeded lessons, not independent discovery of fixes or changes to model weights. Run `python -m tests.acceptance.harness_heldout --focused` with `--repeat` or `--unseen` for each group. The gateway now attributes Pi outcomes to ranked lessons visible within the prompt budget. The paired trials do not validate long-term attribution.

## Build and environment

- The isolated Python suite passed 1,392 tests with 8 skipped and 11 host desktop cases deselected. After the last workbook and attribution changes, 180 targeted tests passed. Counts overlap.
- The uv lock check and desktop TypeScript and Vite production build passed.
- PowerPoint rendered two slides, Word rendered one page and Excel displayed the expected number and exported a table. Pixel checks covered blank pages and edge contact. The Office fixtures were separate from the agent workbook test.
- Five scripted desktop cases passed on an isolated Linux Xvfb desktop with network disabled, no capabilities, a read-only root and disposable scratch space. They checked screenshot pixels, window title, focus, exact text and file save plus editor closure. This does not qualify native Windows or unscripted GUI decisions.
- Telegram getMe and Groq models both authenticated over HTTPS with HTTP 200. No messages or prompts were sent to these services. Delivery and cloud generation remain untested.

## Follow-up checks on 22 December

A later live Office run expanded two input slides to three rendered slides and produced two Word pages. The samples passed bounds and contrast checks. Design judgment and general repair of arbitrary layouts remain open.

The documentation audit reran 72 focused tests covering playback, media controls, web intelligence, Office, completion contracts, browser authorization, Cloudflare plugin installation, pause/resume and verification. All passed. OAuth used simulated credentials and a local callback. No live provider or signed-in playback test was included. The full suite was not rerun during this audit.

## Reliability and packaging follow-up

The expanded regression run passed 264 tests after correcting recurring schedule completion. The subsequent Office suite passed 11 tests including two new simulated render outcomes. Counts overlap. The full suite and live Office repair were not rerun.

Foundry Local Coder 3B repeated the seeded Harness2 comparison. Reports under results/reliability are harness-focused-unseen-1797925632827783200.json (2 wins, 10 ties, 0 losses) and harness-focused-repeat-1797925678837752300.json (1 win, 4 ties, 0 losses). The same task families and earlier scores limit claims of generalization.

Desktop TypeScript and Vite built successfully. A rebuilt 0.1.0 wheel installed with --no-deps in a fresh Python 3.13 virtual environment. The package imported and the scheduler and slide repair source were present. Full dependency installation, signed distribution and machine lifecycle remain open. Cloudflare identity succeeded via the assistant connector only. Arani MCP access remains unverified.

## Browser and Office qualification

- The terminal now distinguishes navigation from follow-up actions on public sites. An exact URL and document title matched in Brave at https://example.com/. Other browsers and live form mutations were not qualified. The Crunchyroll search returned a results page. Retrying the official episode link could not verify the foreground player, progression or fullscreen.
- PowerPoint rendered a deliberately undersized text box in a temporary two-slide deck. The actual overflow detector triggered a split. The second render passed on three slides and read-back preserved all three points in order. Evidence is in results/reliability/live-repair-q65rgapx.
- The gateway conversation subset passed 15 of 15 attempts across five prompts with local inference, averaging 24.05 seconds. The report results/reliability/browser-cycle-reasoning.json correctly failed the full-coverage gate. These repeated cases do not measure unseen task families or prolonged mixed workloads.
- The combined browser, terminal, Pi, verification, OAuth, MCP and Office regression run passed 146 tests. Gmail registration and Arani account-specific Cloudflare access remain pending.

## Executive execution and distribution checks

The first full regression run recorded 1,444 passes, two failures, one skip and 11 desktop exclusions. The mail capability check now follows the actual inbound credential selection. Memory consolidation preserves documented pytest traceback modes while screening the rest of the text. The affected suites passed 77 tests after the fixes. Another 142 focused tests covered planning, verification, dispatch, memory, research and browser behavior. These counts overlap.

The live crawler indexed [Cloudflare Wrangler configuration](https://developers.cloudflare.com/workers/wrangler/configuration/) in a temporary store. Refresh found one unchanged page with no failures. The numeric conflict heuristic compares selected passages, requiring matching statement wording and units. It cannot resolve general contradictions or establish source independence.

Run `python -m tests.acceptance.harness_heldout --focused --transfer` for the cross-domain comparison. Both arms passed all six cases in `results/reliability/harness-focused-transfer-1797933845823850200.json`. This is a ceiling effect. Do not infer a learning improvement.

A desktop production build and unsigned wheel passed a no-cache dependency installation in a fresh environment on the same Windows machine. The check covered 169 packages and CLI help. The original install preceded the final inbox and memory fixes. Windows process-tree isolation, clean-machine lifecycle and signed installation remain open.

### Final Windows rerun

1,450 passed, one optional Docker test skipped and 11 active desktop cases deselected. The suite took 2,416.49 seconds. The terminal history test accounted for 2,041.91 seconds and the UI endpoint test took 180.54 seconds. These are test durations, not per-request inference timings. Investigate both before claiming a latency improvement. The local JUnit report is `results/reliability/executive-final.xml`.

The corrected unsigned wheel was rebuilt and reinstalled in the same fresh environment. Dependency validation and CLI help passed again. SHA-256 for this local candidate is `C425798CC9B97081FC3EA7B958984E269A8E5A86D0DD0565F577509860E9E5AC`.
