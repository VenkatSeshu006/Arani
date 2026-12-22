---
name: python-debugpy
description: Launch or attach debugpy to Python scripts and tests for breakpoint and
  state inspection.
tags:
- python
- debugging
- openclaw-compat
usage_count: 246
last_used_at: '2026-12-15T16:29:07.850470+05:30'
---

# Python Debugpy

Run Python scripts, modules, or `pytest` targets under `debugpy` to expose a DAP debugger, inspect runtime state, and diagnose failures. Verify the active Python environment, port availability, and captured diagnostic output—never guess variable values or stack traces.

## When to use
- Launching a Python script, module, or `pytest` suite with `python -m debugpy --listen ...` for IDE/DAP attachment.
- Diagnosing hangs, unexpected state, or test failures where live breakpoint inspection or `--wait-for-client` is needed.

## When NOT to use
- Simple syntax errors or deterministic unit test failures easily diagnosed with `pytest -vv --tb=short` (prefer direct test runs first).
- Production servers handling live user traffic without explicit approval.

## Core rules
1. **Verify environment and `debugpy` first.** Confirm the target Python interpreter has `debugpy` installed (`python -m debugpy --version`) before launching.
2. **Bind localhost only by default.** Use `127.0.0.1:<port>` (never `0.0.0.0` unless explicitly requested and firewall-safe) to avoid exposing a code-execution DAP port on the network.
3. **Never leave orphan debug processes.** Clean up or stop background `debugpy` sessions when debugging finishes or fails.
4. **Gate side-effecting targets.** Read-only scripts/tests can run in the workspace; scripts that mutate databases, external APIs, or production state require explicit user approval.
5. **Report actual output only.** Quote only observed stack traces, port bindings, and variable/test outputs.
6. **Bounded retries.** Max 3 attempts per step (e.g., if a port is in use, pick a free port rather than retrying the same bound port).

## Workflow

### 1. Check Prerequisites
- Identify the project's Python interpreter (`.venv`, `uv`, `conda`, or system `python`) and run `python -m debugpy --version`.
- Verify the target script, module (`-m`), or `pytest` path exists.
- Confirm the chosen DAP port (default `5678`) is free.

### 2. Launch Under `debugpy`
- For attach-on-start:
  `python -m debugpy --listen 127.0.0.1:5678 --wait-for-client <script.py | -m pytest ...>`
- For non-blocking attach:
  `python -m debugpy --listen 127.0.0.1:5678 <script.py>`
- Pass `--wait-for-client` only when a DAP client (IDE or debugger) is ready to attach, or run as a daemon/background task and inform the user of the `127.0.0.1:<port>` endpoint.

### 3. Verify Postcondition
- Confirm the process is running and listening on `127.0.0.1:<port>` (or completed with exit code `0` if non-waiting), and report exact PID/port/output.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Check `debugpy` version, inspect target script/test, check port | No approval needed |
| Local debug launch | Start `debugpy` on `127.0.0.1` for local tests/scripts | Confirm target and `--wait-for-client` mode |
| High-impact | Bind `0.0.0.0`, debug scripts touching prod DBs/APIs, install `debugpy` | Explicit user approval every time |

- Never expose a `debugpy` DAP port to untrusted networks (`0.0.0.0`)—DAP allows arbitrary expression evaluation.

## Failure handling
- **`No module named debugpy`**: Report that `debugpy` is not installed in the active interpreter and ask before installing.
- **Address already in use (`EADDRINUSE`)**: Switch to another free localhost port (e.g., `5679`) rather than killing unknown processes (max 3 attempts).
- **Script exits immediately before attach**: Re-run with `--wait-for-client` if the user needs to catch early execution.
- **Sandbox port-binding restriction**: Report the sandbox error clearly and ask before running outside the sandbox.

## Report format
- **Goal**: what target is being debugged
- **Actions taken**: exact Python interpreter and `debugpy` command launched
- **Verified state**: listening `host:port`, PID/task status, or observed traceback/exit code
- **Issues / needs from you**: missing `debugpy`, port conflict, or client attach readiness

## Examples

**Good**
> User: "Start `tests/test_parser.py` under debugpy on port 5678 so I can attach VS Code."
> `.venv\Scripts\python.exe -m debugpy --version` OK -> launch `.venv\Scripts\python.exe -m debugpy --listen 127.0.0.1:5678 --wait-for-client -m pytest tests/test_parser.py` in background -> report `127.0.0.1:5678` waiting for client attach.

**Bad**
> Binding `--listen 0.0.0.0:5678`, launching without checking if `debugpy` is installed, or reporting "debugger attached" when the process exited with `ImportError`.

## Quick checklist
- [ ] Active Python interpreter and `debugpy` version verified
- [ ] Bound to `127.0.0.1` (not `0.0.0.0`)
- [ ] Target script/test side effects checked
- [ ] Listening port or exit output verified
- [ ] Retry count <= 3
