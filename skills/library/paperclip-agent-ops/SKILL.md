---
name: paperclip-agent-ops
description: Paperclip (paperclipai/paperclip) goal-driven multi-agent operations model with single-owner tickets, role delegation, budgets, heartbeats, and review gates.
tags: [agents, delegate, team, company, org, budget, heartbeat, ticket, kanban, goal, manage, schedule, orchestrate, review]
---

# Paperclip Agent Ops

Operate Arani's multi-agent workflows using Paperclip's **Goal -> Ticket -> Role Delegation -> Budget -> Heartbeat -> Review Gate** model. Every unit of work must have one accountable owner, bounded resources, and verified completion evidence.

## When to use
- Coordinating multi-step or multi-specialist tasks across Arani agents (`OrchestratorAgent`, `ResearchAgent`, `DataAgent`, `DeveloperAgent`, `WriterAgent`, `DeepEngineeringAgent`, `PiAgentRuntime`).
- Managing recurring agent operations, Kanban/TaskStore tickets, budgets, and verification gates.

## When NOT to use
- Single-turn, trivial questions or 1-file edits that one agent can complete directly without delegation overhead.

## Core rules
1. **Goal & single-owner ticket.** Every task must map to an explicit goal and have exactly one owner tracked in `core/kanban.py` / `TaskStore`.
2. **Least-privilege role delegation.** Route multi-specialist work via `OrchestratorAgent` with bounded tool allowlists per role—never grant write/exec tools to read-only roles.
3. **Fail-closed budgets.** Respect `core/budget.py` step, token, and cost ceilings; halt and escalate when a budget or approval gate is reached.
4. **Heartbeat over busy-wait.** Use scheduled heartbeats (`core/heartbeat.py` + `core/scheduler/`) for periodic checks instead of polling loops.
5. **Independent review gate.** No ticket closes without independent verification (`VerifierAgent` / `TaskCritic`) and persisted task/event evidence.
6. **Bounded retries.** Max 3 retries per failed delegation or ticket step before escalating to the coordinator or user.

## Workflow

### 1. Define Goal & Ticket
- State the measurable goal and acceptance criteria.
- Create or locate the single-owner ticket in `core/kanban.py` / `TaskStore` and assign the appropriate specialist agent.

### 2. Delegate with Bounded Scope
- Pass clear inputs, file/workspace scope, budget limits (`core/budget.py`), and expected output artifacts to the assigned agent.
- For multi-agent pipelines, use `OrchestratorAgent` to sequence dependencies and prevent conflicting concurrent writes to the same files.

### 3. Schedule & Monitor via Heartbeat
- For recurring or long-running operations, register/inspect schedules through `core/heartbeat.py` and `core/scheduler/` rather than `sleep`/poll loops.
- Inspect persisted event logs and budget consumption at each stage.

### 4. Verify & Close Ticket
- Route completed work through `VerifierAgent` or `TaskCritic` (or run deterministic tests/checks).
- Confirm all acceptance criteria and artifacts exist before marking the ticket done.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Inspect Kanban tickets, budget counters, heartbeat schedules, event logs | No approval needed |
| Operational | Assign/delegate tickets, update ticket status, run verification checks | Follow coordinator/budget policy |
| High-impact | Increase budget ceilings, spawn unbounded recurring schedules, destructive repo/data ops | Explicit user approval every time |

- Never bypass `core/budget.py` limits or skip `VerifierAgent` / `TaskCritic` review gates.

## Failure handling
- **Budget exhausted**: Stop execution immediately (fail closed), persist state to the ticket, and report remaining work to the user.
- **Agent stalled or failed**: Retry up to 3 times with clarified scope or reassign; if still blocked, mark ticket blocked and escalate.
- **Missing module/runtime**: Verify `core/kanban.py`, `core/budget.py`, `core/heartbeat.py` availability before assuming state.

## Report format
- **Goal**: overarching objective and ticket ID
- **Actions taken**: delegations, heartbeat/schedule updates, and owner assignments
- **Verified state**: ticket status, budget used, and `VerifierAgent`/`TaskCritic` evidence
- **Issues / needs from you**: budget gates hit, blocked tickets, or pending approvals

## Examples

**Good**
> User: "Run a nightly repo health check and summarize failures."
> Create ticket assigned to `DeveloperAgent` with `core/budget.py` cap -> schedule via `core/heartbeat.py` + `core/scheduler/` -> `VerifierAgent` confirms summary artifact exists -> close ticket with evidence.

**Bad**
> Spawning multiple agents on the same files with no single ticket owner, polling in a `while True` sleep loop, and marking the task complete without verification.

## Quick checklist
- [ ] Explicit goal and single-owner ticket recorded
- [ ] Role allowlist and `core/budget.py` limits respected
- [ ] Heartbeat/scheduler used instead of busy-waiting
- [ ] `VerifierAgent` / `TaskCritic` verification recorded before closing
- [ ] Retry count <= 3
