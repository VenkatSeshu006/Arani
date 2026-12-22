# Arani milestones

All four milestones are active in parallel. [Release evidence](BUILD_QUALIFICATION_20261222.md) and [release blockers](PHASE_STATUS.md) track qualification separately.

| Milestone | Scope | Status |
|---|---|---|
| 1. Smarter and faster Arani | Executive execution, dynamic decomposition, routing and inference, verification and repair, measured Harness2 learning | Active |
| 2. Professional AI employee | Research, coding, Office deliverables, visual understanding, specialist collaboration, long-running projects | Active |
| 3. Autonomous personal assistant | Browser and application control, background work, cross-application workflows, personal memory, account integrations | Active |
| 4. Production release | Windows isolation, security qualification, signed installation, clean-machine verification, continuous release benchmarks | Active |

## Milestone 1 evidence, 22 December 2026

- Planning and dispatch now preserve explicit independent inputs and join dependencies in sequential and parallel execution. A failed prerequisite blocks dependent steps.
- Nested results can invalidate a success claim. The gateway gives a targeted retry instruction for failed planning or missing tool use and suppresses replay when it sees prior execution evidence.
- Polite request variants share model feedback. Routing tests explicitly simulate available RAM. Chat template selection avoids embedding startup. The simulated terminal history test took 36.27 s before and 0.84 s after under profiling. This measures one local test, not model generation.
- Harness2 retains outcome counts when the same lesson is recorded again. A slide formatting failure activates an example on later pipe-format requests. JSON generation stays separate.
- Two overlapping focused runs passed (166 and 52 tests). CI includes tests/test_milestone_one.py.

### Live local comparison

Run python -m tests.acceptance.harness_format_transfer with Foundry Local. The test observes a failed outline, reopens a temporary lesson store and alternates guided and unguided generation order. It evaluates parsed outline structure only.

On qwen2.5-coder-3b-instruct-generic-gpu:2, the development comparison moved from zero wins to one in six. On six fresh topics with the writer's format instructions, unguided passed 0/6 and guided passed 1/6 (exhibition planning). Both failed the other five. Local report is results/reliability/format-transfer-1797953068472345700.json.

Keep this milestone open. Reliable transfer across task families, end-to-end coverage of every execution entry point and representative live routing latency remain unproven. The test does not score factual content or rendered slides.


## Cross-milestone qualification, 22 December 2026

161 focused regression tests passed in 36.38 seconds. CI includes the new delivery tests. This was a local run.

| Scope | Verified in this pass | Still open |
|---|---|---|
| Executive | Nested false results override completion. | Mixed live workloads and Harness2 transfer across domains. |
| Professional work | Numbered slide tables parse in sequence and gaps are rejected. PowerPoint rendered two slides, Word one page and Excel an HTML export. All four fixture images passed pixel checks. | Design judgment, live research and multi-agent project quality. |
| Assistant | Scheduled delivery is withheld when saving job completion or execution history fails. Scheduler recovery and retry tests passed. | Live account workflows, cross-application control, interruption during external side effects and personal recall quality. |
| Release | Vite build, manifest-based asset selection, ZIP and wheel creation passed. A new external virtual environment installed the wheel with cached dependencies. All 169 packages passed compatibility checks. CLI help and installed UI and gateway files verified. | Signed installer, clean Windows VM with empty caches, OS isolation, upgrades and rollback. |

Local Office evidence lives in results/reliability/office-c9t2ma8c/checks.json. The unsigned build is in results/reliability/milestones-4/. Run npm.cmd --prefix desktop run build before packaging to generate the required Vite manifest.

## Windows installer evidence, 22 December 2026

The [managed Windows installer](WINDOWS_INSTALL.md) passed a fresh per-user install with UV_NO_CACHE on the development host. uv checked 168 runtime dependencies and CLI startup passed. A separate offline test installed a second marked build of 0.1.0, copied a memory fixture, rejected an altered ZIP, rolled back and confirmed the newer workspace edit survived. Exclusive session locking and missing-certificate rejection passed.

The test used a development script and a synthetic upgrade. Trusted Authenticode signing and timestamp verification, a pristine Windows test, and database migration compatibility between actual released versions remain open. Scheduled and manual Windows CI now exercise the unsigned lifecycle.
