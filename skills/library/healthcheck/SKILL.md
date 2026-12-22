---
name: healthcheck
description: Audit host security posture, open ports, firewall status, and service health.
tags: [security, diagnostics, openclaw-compat]
---

# Healthcheck

Perform read-only host security and service health diagnostics—inspecting OS/patch state, firewall rules, listening ports, and running services—using standard local system tools. Never modify firewall rules, kill processes, or change system configuration without explicit user approval.

## When to use
- Auditing a local machine or server for open/listening ports, firewall status, pending OS updates, or unhealthy background services.
- Gathering a baseline host health report before deploying or troubleshooting local services.

## When NOT to use
- Debugging application-level code bugs or Node.js runtime breakpoints (use `node-inspect-debugger`).
- Performing unauthorized scanning of external networks or hosts you do not own/manage.

## Core rules
1. **Read-only by default.** Stick strictly to non-destructive diagnostic commands; never alter firewall rules, stop services, or install updates during an audit.
2. **Detect OS first.** Use the right native diagnostic commands for Windows (`pwsh`/PowerShell), Linux, or macOS rather than assuming one platform.
3. **Never bypass privileges.** If a check requires elevation (e.g., `sudo` or Administrator), report what could not be read and ask the user rather than attempting privilege escalation.
4. **Protect sensitive output.** Do not dump environment variables, private keys, `/etc/shadow`, or credentials while inspecting services.
5. **Distinguish observed vs unverified.** Report exact ports, PIDs, and service states observed; never guess what a service is doing if a command failed.
6. **Bounded retries.** Max 3 attempts if a diagnostic command times out, then report partial findings.

## Workflow

### 1. Identify OS & Available Tools
- Determine host OS (`uname -a` on Linux/macOS, `$PSVersionTable` / `systeminfo` on Windows).
- Note whether the shell is running unprivileged or elevated.

### 2. Run Read-Only Diagnostic Checks
Use platform-appropriate read-only commands:
- **Listening ports & processes**:
  - Windows (`pwsh`): `Get-NetTCPConnection -State Listen | Select-Object LocalAddress,LocalPort,OwningProcess`
  - Linux: `ss -tulnp` (or `netstat -tuln`)
  - macOS: `lsof -iTCP -sTCP:LISTEN -nP`
- **Firewall status**:
  - Windows: `Get-NetFirewallProfile | Select-Object Name,Enabled`
  - Linux: `ufw status` or `firewall-cmd --state` or `nft list ruleset`
  - macOS: `/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate`
- **Service health & system load**:
  - Windows: `Get-Service | Where-Object {$_.Status -eq 'Running'}` (filtered to relevant services) and disk space `Get-PSDrive -PSProvider FileSystem`
  - Linux: `systemctl --failed`, `uptime`, `df -h`
  - macOS: `launchctl list` (filtered), `df -h`

### 3. Analyze & Prioritize Findings
- Highlight:
  - Firewall disabled on public/all profiles
  - Unexpected services bound to `0.0.0.0` / `::` (publicly reachable) instead of `127.0.0.1`
  - Failed system services or critically low disk space (< 10% free)

### 4. Propose Remediation (if requested)
- Present specific, reversible remediation steps for user approval before executing any change.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Checking listening ports, firewall state, disk space, failed services | No approval needed |
| System mutation | Enabling/modifying firewall rules, restarting/stopping services, installing OS updates, killing PIDs | Explicit user approval for the exact command |

- Never run external port scans against third-party hosts.

## Failure handling
- **Permission denied / requires elevation**: Report which check needed admin/`sudo` and include the partial results that succeeded.
- **Command not found**: Fall back to the platform's standard equivalent (e.g., `ss` -> `netstat`, `ufw` -> `iptables`/`nft`) up to 3 attempts.
- **Sandbox restrictions**: If a local diagnostic command is blocked by sandbox policy, report the exact block rather than working around it.

## Report format
- **Host**: OS, architecture, privilege level
- **Firewall**: enabled/disabled per profile
- **Listening ports**: port, bind address (`127.0.0.1` vs `0.0.0.0`), process/PID
- **Service & resource health**: failed services, disk usage
- **Risks & recommended actions**: prioritized findings and proposed next steps (if any)

## Examples

**Good**
> User: "Check if my Windows machine has any ports exposed on 0.0.0.0 and verify the firewall is on."
> Runs `Get-NetFirewallProfile | Select-Object Name,Enabled` and `Get-NetTCPConnection -State Listen` → sees Domain/Private/Public firewalls `True`, and port `8080` bound to `0.0.0.0` by PID `4120` → looks up PID `4120` → reports findings clearly without changing any firewall rule.

**Bad**
> Immediately runs `Stop-Process -Id 4120` or alters Windows Firewall rules without asking, or reports "all secure" when `ss -tulnp` failed with permission denied.

## Quick checklist
- [ ] OS and privilege level identified
- [ ] Only read-only diagnostic commands executed
- [ ] Listening ports checked for `0.0.0.0` / `::` exposure
- [ ] Firewall status verified per profile
- [ ] No secrets or env vars dumped
- [ ] Any remediation gated on explicit approval
