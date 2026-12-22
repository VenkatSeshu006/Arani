---
name: control-ui
description: Inspect, configure, and troubleshoot Arani's web Control UI and gateway settings.
tags: [ui, gateway, openclaw-compat]
---

# Control UI

Inspect Arani's web Control UI and gateway status, verify port bindings and local configuration files, and diagnose or apply approved gateway settings changes without disrupting active sessions.

## When to use
- Checking whether the Control UI or local gateway server is running and healthy.
- Inspecting gateway port, host binding, CORS/origin config, or Control UI static/dev endpoints.
- Troubleshooting UI connection failures, WebSocket errors, or config mismatches.

## When NOT to use
- Operating the browser visually (delegate live browser interaction to a browser workflow/subagent).
- Exposing local gateway ports to the public internet without explicit user approval.
- Editing auth tokens, API keys, or production gateway configs without confirmation.

## Core rules
1. **Inspect before changing.** Read the gateway config file and check live process/port status before editing any setting.
2. **Never expose secrets.** Redact gateway auth tokens, session secrets, and API keys when displaying config files or logs.
3. **Prefer non-disruptive health checks.** Use `curl` / HTTP health checks and read-only CLI status commands before restarting anything.
4. **Back up config before edits.** Note or back up the current gateway config before modifying ports, bindings, or auth settings.
5. **Gate restarts and binding changes.** Stopping, restarting, or changing bind addresses (`127.0.0.1` vs `0.0.0.0`) requires explicit user approval.
6. **Bounded retries.** Max 3 attempts per health check or restart; inspect logs if a service fails to come up.

## Workflow

### 1. Check Process, Port & Config
- Locate the gateway/Control UI config file and check active listeners on the configured port (e.g., `Get-NetTCPConnection` on Windows or `ss -tulpn` / `lsof -i` on Unix).
- Probe the local health endpoint (e.g., `curl -sS -i http://127.0.0.1:<port>/health` or the configured Control UI URL).

### 2. Diagnose Issues
- If the UI fails to load or connect: check server logs, port conflicts, bind host, and browser/WebSocket origin settings.
- Separate server-side issues (process down, port in use, bad config) from client-side issues (wrong URL, stale token).

### 3. Apply Approved Fix & Restart
- Propose the exact config diff or restart command to the user and obtain approval.
- Apply the change, validate the config syntax, and restart the service only if approved.

### 4. Verify Postcondition
- Re-probe the Control UI HTTP endpoint and verify the process is listening cleanly with no startup errors in logs.

## Approval & safety
- **Read-only (no approval needed):** Checking process status, listening ports, HTTP health probes, reading config (with secrets redacted) and logs.
- **Write / disruptive (explicit approval every time):** Editing gateway config, changing bind address/ports, rotating tokens, or stopping/restarting the Control UI server.
- Keep local bindings on `127.0.0.1` unless the user explicitly asks for LAN/external binding and understands the security impact.

## Failure handling
- **Port already in use:** Identify the conflicting PID/process and report it; do not kill unknown processes without approval.
- **Sandbox network restriction on localhost:** If a sandboxed probe cannot reach an already-running host server, note the boundary and ask the user or run the check in the appropriate context.
- **Server fails to start after edit:** Show the exact error log lines, revert the config change if needed, and stop after 3 attempts.

## Report format
- **Goal**: Control UI / gateway inspection or troubleshooting target
- **Actions taken**: status commands, HTTP probes, and any approved config edits
- **Verified state**: confirmed process status, listening port, and HTTP response
- **Issues / needs from you**: port conflicts, log errors, or pending restart approval

## Examples

**Good**
> User: "Why isn't the Control UI loading on port 18789?"
> Check listening port `18789` → no listener found → check gateway logs → find config JSON syntax error on line 14 → show diff to user → user approves fix & restart → probe `http://127.0.0.1:18789/` returns `200 OK` → report verified state.

**Bad**
> Binding the gateway to `0.0.0.0` or killing running processes and printing raw auth tokens in chat without asking.

## Quick checklist
- [ ] Config file and listening port inspected first
- [ ] Secrets/tokens redacted in all outputs
- [ ] Explicit approval obtained for config edits or restarts
- [ ] Health endpoint re-probed after changes
- [ ] Retries ≤ 3
