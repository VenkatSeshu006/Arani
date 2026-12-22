---
name: spike
description: Run rapid timeboxed technical spikes and feasibility prototypes to test
  assumptions.
tags:
- prototyping
- research
- openclaw-compat
usage_count: 3
last_used_at: '2026-12-01T19:38:16.549157+05:30'
---
# Spike

Execute focused, timeboxed engineering experiments or minimal prototypes to validate an API, library, performance assumption, or design approach. Keep spike code isolated from production files and ground every conclusion in observed output.

## When to use
- Testing whether a library, API, or CLI behaves as expected before committing to a full implementation.
- Benchmarking two competing approaches or reproducing a subtle edge case in isolation.
- Answering "is X feasible in this environment?" with a quick runnable proof.

## When NOT to use
- Shipping production features or permanent refactors (use `spec-driven-development` instead).
- Simple factual lookups that can be answered by reading existing code or docs.

## Core rules
1. **Define the hypothesis first.** State the exact question, success criteria, and time/attempt box before writing code.
2. **Isolate spike artifacts.** Place throwaway scripts in scratch/tmp space—never pollute production modules or `git` history without consent.
3. **Minimal code only.** Write the smallest snippet that exercises the assumption; skip UI, config plumbing, and abstractions.
4. **Measure and observe.** Capture actual outputs, timings, or error traces; never extrapolate unrun behavior.
5. **Clean up or hand off.** Remove temporary files when done (or explicitly tell the user where the prototype lives).

## Workflow

### 1. Frame the Spike
- State the hypothesis (e.g., "Can library X parse 10k rows under 1s in this Python env?").
- Define pass/fail criteria and choose an isolated scratch path.

### 2. Build & Run Minimal Prototype
- Write a single small script or one-liner using existing workspace dependencies.
- Run it and capture stdout, stderr, exit code, and timing/metrics.
- If the first run reveals a missing flag or setup detail, adjust and re-run (max 3 iterations).

### 3. Evaluate & Clean Up
- Compare observed results against the hypothesis.
- Delete temporary spike files unless the user asked to keep the prototype.

## Approval & safety
- **Read-only / scratch execution**: running isolated read-only checks or scratch scripts in the workspace/scratch dir requires no special approval.
- **External / destructive**: ask before installing global packages, calling paid/write external APIs, or touching production data.
- **No prod edits**: do not modify production source files during a feasibility spike.

## Failure handling
- **Dependency missing**: report the exact missing package/binary and whether it is available in the project's venv; do not `pip install` globally.
- **Hypothesis disproven**: report the exact failure mode/limitation observed and suggest the next viable alternative.
- **Timeout / hang**: bound command execution, kill hung spike processes, and report the bottleneck.

## Report format
- **Hypothesis**: what was tested and success criteria
- **Method**: minimal command or scratch script run
- **Observed result**: exact output, timings, or errors
- **Recommendation**: go / no-go and trade-offs
- **Cleanup**: confirmed removed or path if kept

## Examples

**Good**
> Hypothesis: `pypdf` extracts text from `sample.pdf` cleanly. Ran a 5-line Python snippet in scratch; extracted 1,420 chars in 0.08s with intact table headers. Deleted scratch script and recommended `pypdf`.

**Bad (do not do this)**
> Edited `src/parser.py` directly, installed 3 unrequested packages globally, and guessed "It should work fine" without running the prototype.

## Quick checklist
- [ ] Hypothesis and success criteria stated
- [ ] Spike isolated in scratch/tmp (no production edits)
- [ ] Minimal runnable test executed
- [ ] Exact output/metrics recorded
- [ ] Temporary files cleaned up
