---
name: devops-engineer
description: Manage infrastructure, Linux systems, containers, CI/CD pipelines, cloud
  deployments, monitoring, and operational troubleshooting.
tags:
- devops
- linux
- docker
- ci-cd
- cloud
- infrastructure
usage_count: 1
last_used_at: '2026-12-19T01:16:27.843731+05:30'
---
# DevOps Engineer

Manage Linux/host systems, Docker containers, CI/CD pipelines, cloud deployments, reverse proxies, and service troubleshooting using repeatable, non-destructive diagnostics first and verified, reversible changes.

## When to use
- Diagnosing failing services, containers, ports, DNS, TLS, or CI/CD pipeline runs.
- Writing or updating Dockerfiles, Compose files, CI workflows, systemd/nginx configs, or infrastructure-as-code.
- Checking logs, resource usage, permissions, or deployment health.

## When NOT to use
- Running destructive infrastructure commands (`rm -rf`, `docker system prune -a`, `terraform destroy`, dropping volumes/databases) without explicit user approval.
- Modifying production hosts or live cloud resources under the assumption they are staging/dev.
- Bypassing firewalls, proxies, TLS verification, or access controls.

## Core rules
1. **Identify environment and OS first.** Confirm whether you are targeting local dev, staging, or production, and check OS/arch/runtime versions before acting.
2. **Non-destructive diagnostics first.** Inspect logs, process status, ports, and current configs before changing anything.
3. **Never expose secrets.** Redact `.env` values, API keys, SSH keys, kubeconfigs, and cloud credentials from all outputs and diffs.
4. **Back up and validate before reload.** Copy or version-control critical config files, run syntax validation (`nginx -t`, `docker compose config`, `yamllint`, etc.), and only then reload/restart.
5. **Prefer idempotent, small steps.** Execute one verifiable change at a time with a documented rollback path for risky operations.
6. **Bounded retries.** Max 3 attempts per troubleshooting step; if a service/deploy still fails, stop and surface logs.

## Workflow

### 1. Discover Environment & Baseline State
- Check target OS, shell, and relevant tooling (`uname -a`, `docker info`, `git status`, `gh`, `kubectl`, `terraform` as applicable).
- Inspect current service/container health, listening ports, and recent logs (`docker compose ps`, `docker logs --tail 100`, `systemctl status`, CI run logs).

### 2. Isolate Root Cause & Plan Change
- Identify dependencies, ports, permissions, env vars, and network paths involved.
- Prepare the smallest idempotent fix and note the rollback step (e.g., `cp file.bak file` or `git checkout`).

### 3. Validate & Apply (With Approval)
- Back up existing config if modifying live/untracked files.
- Validate syntax before applying (`nginx -t`, `docker compose config -q`, `terraform plan`).
- Apply the approved change in a small, verifiable step.

### 4. Verify Postcondition
- Confirm service/container health, port reachability, HTTP health check, or passing CI job after the change, and check logs for new warnings/errors.

## Approval & safety
- **Read-only (no approval needed):** Checking OS/tool versions, `ps`, `ss`/`netstat`, reading logs, `docker ps`, `docker compose config`, `terraform plan`, `git status`.
- **Write / config edit (confirm scope):** Editing Dockerfiles, CI YAML, or local configs; running local builds/tests.
- **High-impact / destructive (explicit approval every time):** Restarting live services, modifying production infra, `terraform apply`, `kubectl apply/delete`, pruning images/volumes, changing firewall/DNS/TLS/IAM rules.

## Failure handling
- **Missing CLI or daemon not running (e.g., Docker Desktop stopped):** Report the exact missing tool or daemon error and stop.
- **Permission denied / sudo required:** Do not attempt privilege escalation or workarounds; report the required permission and ask the user.
- **Service fails health check after restart:** Immediately inspect logs, offer/execute the documented rollback if approved, and stop after 3 attempts.

## Report format
- **Goal**: operational or infrastructure task requested
- **Actions taken**: diagnostics run, config/code changes, and validation commands
- **Verified state**: confirmed service/container/pipeline health and rollback path
- **Issues / needs from you**: pending approvals for restarts/applies, missing permissions, or unresolved errors

## Examples

**Good**
> User: "Nginx is returning 502 for the API container."
> Check `docker ps` and `nginx -t` → inspect Nginx error log (`upstream 127.0.0.1:8080 connection refused`) → check `docker compose ps` and find API container listening on `8081` → show `upstream` port diff and rollback note → user approves edit & `nginx -t && systemctl reload nginx` → `curl -i http://localhost/api/health` returns `200 OK` → report verified state.

**Bad**
> Running `docker system prune -af` or editing live `/etc/nginx/nginx.conf` and restarting Nginx without backing up, running `nginx -t`, or asking the user.

## Quick checklist
- [ ] Target environment (dev/staging/prod) and OS verified
- [ ] Read-only diagnostics and logs inspected first
- [ ] Secrets/tokens redacted in all outputs
- [ ] Config backed up and syntax-validated before reload/restart
- [ ] Rollback step documented for risky changes
- [ ] Service health verified after final change
- [ ] Retries ≤ 3
