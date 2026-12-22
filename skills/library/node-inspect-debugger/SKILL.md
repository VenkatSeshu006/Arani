---
name: node-inspect-debugger
description: Attach to and debug Node.js processes using the V8 inspector protocol
  and node-inspect.
tags:
- nodejs
- debugging
- openclaw-compat
usage_count: 75
last_used_at: '2026-12-21T13:42:43.242615+05:30'
---
# Node Inspect Debugger

Debug Node.js scripts and running services using `node --inspect`, `node --inspect-brk`, or `node inspect` via the V8 Inspector Protocol. Inspect call stacks, set breakpoints, and evaluate read-only expressions safely without hanging non-interactive shells or leaking secrets.

## When to use
- Stepping through a Node.js script with `node inspect` or attaching to a running Node.js process listening on an inspector port (`127.0.0.1:9229`).
- Capturing stack frames, variable state, or unhandled exception locations at runtime.

## When NOT to use
- Connecting to paired remote compute/companion nodes (use `node-connect`).
- Host-wide OS port/firewall audits (use `healthcheck`).

## Core rules
1. **Verify Node.js and target first.** Confirm `node --version` and verify the exact script path, PID, or inspector host:port (`127.0.0.1:9229`) before attaching.
2. **Never bind inspector publicly.** Keep `--inspect` bound to `127.0.0.1` (default); never bind `--inspect=0.0.0.0` on untrusted networks.
3. **Avoid hanging interactive REPLs.** When running `node inspect` from automated commands, use bounded scripts/timeouts or WebSocket/HTTP inspector queries (`/json/list`) so commands exit cleanly.
4. **Gate process signals and state mutations.** Sending `SIGUSR1` to a production PID, mutating live variables, or killing a running process requires explicit user approval.
5. **Protect sensitive runtime state.** Do not dump `process.env`, database credentials, or auth tokens when inspecting scope variables.
6. **Bounded retries.** Max 3 attempts to attach or reproduce, then stop and report.

## Workflow

### 1. Check Prerequisites & Target
- Verify Node.js: `node --version`
- Identify the target mode:
  - **Launch under inspector**: `node --inspect-brk=127.0.0.1:9229 path/to/app.js`
  - **Attach to existing inspector**: verify `http://127.0.0.1:9229/json/list` returns the target debuggable session.
  - **Enable inspector on running PID** (only with user approval): `kill -SIGUSR1 <pid>` on POSIX.

### 2. Inspect State & Breakpoints
- Set targeted breakpoints at the suspected file/line (`sb('file.js', line)` or DevTools protocol `Debugger.setBreakpointByUrl`).
- Resume execution to hit the breakpoint, then inspect:
  - Call stack (`bt` / `Debugger.paused` callFrames)
  - Local variables in the relevant frame (excluding secrets/env)
- Keep expression evaluations read-only; do not mutate live state unless testing a specific hypothesis with user approval.

### 3. Clean Up & Verify
- Detach/close the inspector session cleanly so no orphaned debug processes or bound port `9229` remain.
- If a bug was fixed in code, re-run the script or test suite normally (without `--inspect-brk`) to verify the fix.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only / local debug launch | `node --version`, checking `127.0.0.1:9229/json/list`, debugging a local test script | No approval needed |
| Live process attach / mutation | Sending `SIGUSR1` to a running PID, evaluating mutating expressions, killing processes | Explicit user approval with PID/impact |

- Never expose port `9229` on `0.0.0.0` (anyone who can reach the inspector port can execute arbitrary code).

## Failure handling
- **Port `9229` already in use (`EADDRINUSE`)**: Report the conflict and pick a free local port (e.g., `--inspect=127.0.0.1:9230`) or check what is already listening.
- **Cannot connect / `ECONNREFUSED`**: Verify the target process is actually running with `--inspect` and listening on `127.0.0.1` (max 3 retries).
- **Source maps / TypeScript mismatch**: Note whether `--enable-source-maps` or `tsx`/`ts-node` is needed if line numbers do not match compiled JS.

## Report format
- **Target**: script path or PID + inspector endpoint (`127.0.0.1:<port>`)
- **Breakpoints / frames**: file, line, and call stack observed
- **Observed state**: relevant variable values or exception details (secrets redacted)
- **Cleanup & verification**: confirmed debug session closed and any follow-up test result

## Examples

**Good**
> User: "Debug why `scripts/sync.js` throws `TypeError` on line 42."
> Checks `node --version` → launches `scripts/sync.js` under local inspector on `127.0.0.1:9229` → breaks at `scripts/sync.js:42` → observes `payload.items` is `undefined` → closes inspector cleanly → reports exact stack frame and root cause.

**Bad**
> Launches `node --inspect=0.0.0.0:9229`, dumps `process.env` in the debug console, or leaves a hung `node inspect` process running in the background.

## Quick checklist
- [ ] `node --version` and target script/PID verified
- [ ] Inspector bound only to `127.0.0.1` (never `0.0.0.0`)
- [ ] No `process.env` or secrets dumped during inspection
- [ ] Explicit approval obtained before signaling/mutating live processes
- [ ] Debug session and child processes cleaned up
- [ ] Retry count <= 3
