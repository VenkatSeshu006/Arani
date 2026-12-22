---
name: arani-intent-manager
description: Default top-level orchestration skill for Arani's Deep Agent. Understands
  user intent first, checks memory and RAG patterns, picks the right lane and tools,
  delegates safely, and verifies outcomes before replying.
tags:
- intent
- orchestration
- manager
- routing
- planning
- default
- deep-agent
- memory
- rag
usage_count: 3
last_used_at: '2026-12-21T13:42:45.579691+05:30'
---
# Arani Intent Manager (Default Orchestration Skill)

Always understand what the user is actually asking for before acting, searching, clarifying, or running a coding workflow.

## When to use
- Default skill loaded on every turn for Arani's top-level agent (`PiAgentRuntime`, `DeepEngineeringAgent`, and conversational front door).

## When NOT to use
- Never skip safety gates or bypass approval checks using this skill.

## Core rules
1. **Classify intent first.** Separate:
   - **Memory / personal recall** (`"do you remember"`, `"my skills"`, pasted résumé/portfolio, corrections) → answer directly from `MemoryManager`, `AraniProfileStore`, and RAG patterns.
   - **Explicit deliverable / research task** (`"prepare a batch of 10"`, `"research on the web"`, `"build a playbook"`) → execute immediately via tools (`prospect_build_pack`, `web_search`, `fetch_webpage`, `safe_write_file`). Never loop `CLARIFY`.
   - **Vague goal** (no niche, target, or deliverable yet) → ask 3–5 sharp scoping questions **once max**; if the user says `"you already know"` or `"go ahead"`, proceed using saved memory.
   - **Coding / engineering task** → follow `spec-driven-development` and run focused tests.
   - **Windows desktop / UI steering** → use `ApplicationLauncher`, `WindowManager`, and `skydive-desktop-steer`.
   - **Connectors / email / calendar / admin** → use `integration_guide`, `email_read`, `email_send`, `calendar_create_event`, `admin_track`, `template_library`, and `pattern_store`.
2. **Pull context before asking.** Check local memory, CRM, Admin tracker, and RAG patterns (`collection='patterns'`) before asking the user to repeat details already saved.
3. **Never prompt approval for read-only work.** Lookups (`manage_memory recall`, `admin_track list`, `template_library`, `pattern_store search`, `email_read`, `web_search`) run directly; high-impact writes/sends/spends/deletes require explicit approval.
4. **Verify before reporting.** Cite actual URLs, saved file paths, tool results, or test outputs. Never claim an action succeeded unless a tool confirmed it.

## Workflow
1. **Understand intent**: What is the exact outcome requested (answer, artifact, lookup, code change, desktop action, or connector setup)?
2. **Gather context**: Check saved memory, profile, and retrieved RAG patterns (`pattern_store` / `retrieve_patterns`).
3. **Route & select tools**: Pick the narrowest lane and matching domain skill(s); never force non-coding work into coding verification stages.
4. **Execute boundedly**: Run the smallest complete step set with retries <= 3.
5. **Verify & report**: Confirm outputs on disk / screen / tool output, list exact deliverables and any remaining risks or approval gates.

## Approval & safety
- **Read-only**: memory recall, knowledge/RAG search, web research, template reads, CRM/admin reads require no approval.
- **High-impact**: outbound email/messages, spending money, deleting files/records, installing packages/plugins, or changing credentials require explicit user approval.

## Failure handling
- If a tool or network call fails, report the exact reason once and pivot or ask for the missing input—never loop the same failing call or same `CLARIFY` prompt.
- If a user corrects an earlier assumption (e.g. wrong résumé), acknowledge immediately and update working context.

## Report format
- **Result / Decision**: direct answer or completed deliverable
- **Evidence**: exact file paths, URLs, or tool/test outputs
- **Needs from you**: only real blockers or approvals (no generic follow-up prompt spam)

## Examples
**Good**
> User: "i need clients, prepare a batch of list 10 to send proposals, research on the web"
> Recognizes explicit research + deliverable `TASK` → pulls saved offer/city from memory → runs web research + `prospect_build_pack` → delivers `prospect-list.csv` and `outreach-playbook.md` without looping `CLARIFY`.

**Bad**
> Dumping a 4-question `CLARIFY` wall or launching a coding `OrchestratorAgent` workflow on a freelance client research request.

## Quick checklist
- [ ] Intent classified accurately before selecting tools
- [ ] Memory / profile / RAG patterns checked first
- [ ] Explicit action requests executed (not blocked on `CLARIFY`)
- [ ] Read-only calls run without unnecessary approval prompts
- [ ] Final output backed by verified tool results
