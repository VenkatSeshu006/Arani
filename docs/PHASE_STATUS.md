# Arani Production Readiness

## Release decision

**NO-GO for production distribution or unattended use.** Arani is being qualified for one local Windows user with Foundry Local. Current development checks pass, but Windows egress behavior, clean-machine installation, live desktop acceptance, and release packaging are not qualified.

Do not treat old numbered phase plans, parity reports, or completion summaries as evidence. This page and the linked operational documentation describe the current release state.

## Remaining work as of 22 December 2026

Start with [build qualification](BUILD_QUALIFICATION_20261222.md) for measurements and [deployment](DEPLOYMENT.md) for acceptance procedures. Keep API and UI listeners on loopback. Origin checks alone cannot authenticate clients.

### P0 Windows release blockers

| Area | Evidence so far | Required before release |
|---|---|---|
| Network isolation | Earlier probes reached a private gateway from Python and Chromium. The application network switch controls only managed features. | Demonstrate OS enforcement for Arani and its descendants across public and private IPv4 and IPv6, preserve loopback and confirm unrelated apps still work. Repeat with browser and desktop actions. |
| Native desktop | Windows Sandbox fixture rebuilt and import-tested. Guest now reports actual DPI and exercises resized controls. Native execution is pending. | Use a disposable Windows VM to verify focus, coordinates, exact saved text, cancellation and recovery across representative apps and display scales. |
| Packaging | Cache-disabled locked sync and wheel installation passed on the build host. All 169 packages passed dependency checks and the CLI opened. The desktop build passed. | Qualify an app-owned UI runtime and signed installer on clean Windows with empty caches. Exercise install, upgrade, rollback, backup, restore, retention and uninstall. Repeat CI and dependency checks from clean inputs. |

### P1 Quality and autonomy

The gateway, specialist dispatcher and step runner share negative-result checks. Ordered handoffs cover a bounded set of instructions. Universal decomposition and self-repair remain open. The dispatcher limits concurrency under Windows physical memory pressure. VRAM-aware scheduling is unqualified.


| Area | Evidence so far | Next acceptance test |
|---|---|---|
| Research | A live Cloudflare page was indexed once and unchanged on refresh. Matching numerical statements with conflicting values in selected passages trigger review. | Test multiple publishers, paraphrases, tables, dated claims and inaccessible sources. |
| Harness transfer | The six new cross-domain prompts scored 6/6 with guidance and 6/6 without. | Measure naturally acquired lessons on harder tasks with baseline errors. |
| Task execution | The local model answered 1,200 short probes without request errors. Only 702 matched exactly. | Run sustained mixed agent jobs with long contexts, interruptions and retries. Score actual files and tool results. Compare repeated coding latency and correctness under the same load. |
| Harness2 and memory | Seeded lessons improved one of five repeated failures. The original paired group had one regression. | Test independently discovered repairs on unrelated held-out tasks across restarts. Check wrong recall, duplicate preferences, project isolation and regressions. |
| Executive and specialist workflows | Selected tasks have outcome checks. Verified Work remains opt-in. | Test partial specialist failures, independent source checks, approval refusal, restart and recovery. Confirm no duplicate side effects or success claims without evidence. |
| Browser playback | Normal browser profile selection is automatic. Focused tests exercise playback verification. | Run the requested episode in Brave. Observe series, episode, advancing playback, fullscreen and final window. Confirm a login wall or stalled player prevents success. No profile confirmation is required. |
| Office | Live Word and PowerPoint samples rendered. Dense points reflow, and checks flag faint pages and overflowing slide text. | Review varied decks, charts, tables and workbooks for readability, factual coverage and hierarchy. A single slide split and recheck passed simulated render tests. Exercise real overflow and review the repaired output. Existing arbitrary files remain outside the demonstrated repair scope. |
| Accounts and plugins | Telegram and Groq authenticated in earlier read-only probes. Live public Cloudflare documentation search passed through Arani. Account access remains unverified. | Test Gmail consent and refresh with a registered app. Verify permitted MCP discovery and reads with real credentials. Message delivery and cloud generation require separate authorized tests. |
| Background jobs | Persisted jobs can run at startup. Claim checks, optional approval expiry and cancellation have regression coverage. | Exercise missed schedules, cancellation, approval expiry, duplicate suppression and recovery on a clean profile. |

### Evidence and reproduction

- [21 December capability review](CAPABILITY_REVIEW_20261221.md) preserves crawler comparisons and individual coding timings. The [22 December report](BUILD_QUALIFICATION_20261222.md) supersedes earlier status totals. Do not add overlapping test counts.
- Use the [acceptance guide](../tests/acceptance/README.md) for bounded runs. Prepare a Windows guest with `python -m tests.acceptance.prepare_windows_guest`. Guest preparation alone does not qualify desktop execution.
- Follow [Operations](OPERATIONS.md) for policy and startup settings. Build the release wheel with the [repository instructions](../README.md). Plain `uv build` supplies the development launcher only.

## Verified Work Status

- **Implemented behind `verified_work.enabled: false`**: `core/verification/` (`types.py`, `source_check.py`, `ledger.py`, `result_check.py`, `judge.py`, `workspace.py`), Pi loop gating + pause/resume + `deliverable_signoff`, `arani resume <task_id>`, desktop status recognition, tests (`tests/verification/`, `tests/test_pi_pause_resume.py`), and scripted acceptance evidence (`results/verified-work-20261219/report.json`).
- **Scope note**: Provides structural and verbatim-evidence checks only, not proof of semantic correctness. Release status remains **supervised-local only**.
