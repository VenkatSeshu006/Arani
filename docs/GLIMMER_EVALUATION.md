# Muse Glimmer local evaluation

Goal: decide whether Muse Glimmer (30B, open-weight) is worth adding as an optional local model next to Qwen 0.5B / 1.5B / Coder 3B.
Status: NOT adopted. No default config changes until the decision gate passes.

## 0. Feasibility (stop here if it fails)
- [ ] Record GPU VRAM, system RAM and free disk.
- [ ] Find the official Glimmer weights on Meta's Hugging Face page, not a repost. Record repo, revision, quantization (e.g. Q4) and file SHA-256.
- [ ] Confirm the Apache 2.0 license text in the repo itself.
- [ ] Gate: the quantized model loads with headroom while the embedding model stays loaded. Note how much runs on CPU vs GPU.
  If it needs heavy CPU offload, record that now. Expect it to fail the latency gate later.

## 1. Serve it (loopback only)
- Run it with Ollama, llama.cpp or vLLM, bound to 127.0.0.1 on a separate port. Never 0.0.0.0.
- Record runtime name and version, port, context size, and quantization.
- **Check** `core/llm.py`: does it accept a non-Foundry loopback endpoint? If it only discovers Foundry, add a configured-endpoint path that keeps the existing loopback validation.
- Keep `security.allow_network` and cloud routing unchanged during the test.

## 2. Probe A: ROUTING_EXPERIMENT prompts
Reuse the exact prompts from `docs/ROUTING_EXPERIMENT.md`:
8 chat, 4 coding expressions, 2 plan orderings, 2 traces.
- Same system instruction, temperature 0, one warm request per case, load time excluded.
- Record seconds and peak memory per case, as in the existing tables.
- If Glimmer emits reasoning text, the 72-token limit will truncate it. Run once at 72 for comparison and once with a higher limit. Report both.
- Pass bar to beat: chat 7/8 (1.5B), expressions 3/4 and plans 1/2 (Coder 3B).
- Add manual review for invented facts. The "Cedar budget" case should answer that the budget is not given.

## 3. Probe B: raw soak
Baseline: 300/400 correct, with the failures in substring slicing and repetitive-input extraction.
```powershell
uv run --locked python -m tools.foundry_soak --mixed --requests 400 --interval-seconds 0.35 --output results/glimmer-<date>/raw.json
```
- **Check** whether the runner accepts an endpoint or model flag. It was written as Foundry-only. If you extend it, keep the loopback check and do not remove the bounded-retry behavior.
- Report accuracy, p50/p95/max latency, errors and longest failure streak.
- Compare the two failure categories directly against the 3B baseline.

## 4. Probe C: task-level
- Run the coding cases (code_001, code_002) and the research cases that failed earlier, with cloud disabled.
- Run `uv run --locked python -m tests.acceptance.harness_heldout` and again with `--focused`. Compare each against its own control.
- Test adaptive routing only as opt-in: `model.routing.adaptive_enabled` stays off by default.

## 5. Probe D: stability
- Kill the model server mid-request, restart it, then confirm bounded retry and no duplicate writes.
- Run 30 minutes of mixed requests and track memory growth.
- Confirm Foundry models still work afterwards (no GPU memory contention).

## 6. Decision gate
Adopt only as an optional task-tier model if ALL hold:
- [ ] Accuracy above Coder 3B on Probes A and B, with the same prompts and limits.
- [ ] p95 latency acceptable for supervised use (set the number before running).
- [ ] Zero unrecovered transport errors in Probe D.
- [ ] Peak memory leaves room for the OS, Foundry and the embedding model.
- [ ] No regression on the held-out Harness2 cases.
Otherwise record the result and keep it disabled.

## 7. Evidence
Store everything under `results/glimmer-<date>/` and never overwrite earlier runs. Save: model revision and hash, runtime version, hardware, raw JSON, and a short results table here.

## Evaluation Status (2026-12-19 — This Host)

**Feasibility Gate Verdict: STOP / NOT ADOPTED on this machine.**

| Check | Observed |
|---|---|
| GPU / VRAM | `NVIDIA GeForce RTX 3050 A Laptop GPU`, **4,094 MiB total / 2,924 MiB free** |
| Free Disk (`C:`) | **170.9 GB free** (339.5 GB used) |
| System RAM | `Get-CimInstance` restricted in sandbox (check locally in PowerShell) |
| Local runtimes on `PATH` | `ollama`, `llama-server`, `vllm` — **none installed** |
| Glimmer 30B (Q4 ~16–18 GB) | Does **not** fit in 4 GB VRAM with Foundry + embedding model loaded |
| `core/llm.py` loopback override | **Implemented**: `AraniLLM(..., local_base_url=...)` with strict loopback validation |
| `tools/foundry_soak.py` flags | **Implemented**: `--base-url`, `--model`, `--max-tokens`, and `longest_failure_streak` |
| Literal routing (`_literal_answer`) | Verified covers both 300/400 failure classes: substring slicing (`print('dock'[1:3]) -> oc`) and repetitive-input extraction (`Final code: R72 -> R72`) |

Evidence file: `results/glimmer-20261219/hardware-and-readiness.json`.