---
name: prospect-outreach
description: Research freelance or business prospects, inspect their websites for concrete signals, rank Priority A/B/C targets, build `prospect-list.csv` and `outreach-playbook.md`, and sync leads to CRM without sending unapproved messages.
tags: [prospects, clients, freelance, outreach, playbook, csv, crm, leads]
---

# Prospect Research & Outreach Playbook

Build evidence-ranked prospect lists and personalized outreach playbooks from real website checks, rather than returning generic advice or unverified link lists.

## When to use
- User asks to find freelance clients, build a prospect list, create an outreach playbook, or research local/niche businesses to pitch.
- User shares a résumé, portfolio URL, or offer focus and wants concrete positioning, packages, and ranked targets.

## When NOT to use
- Sending cold emails, WhatsApp messages, or DMs automatically without explicit user approval.
- Fabricating business contacts, phone numbers, typos, or claims not observed in tool output.

## Core rules
1. **Scope before researching.** If the user hasn't specified their offer, target industry/location, or portfolio/skills, briefly state how you can help end-to-end and ask 3–5 sharp scoping questions first.
2. **Inspect real targets.** Use `web_search`, `fetch_webpage`, and `prospect_build_pack` to check actual sites for concrete signals: missing site, blank/empty page (note to verify in browser), HTTP-only, outdated year copy, or missing enquiry/booking flow.
3. **Rank by need (`A` / `B` / `C`).** Lead with Priority `A` (missing/broken/outdated sites), `B` (thin/no enquiry flow), and `C` (polished sites -> small pilot add-on only).
4. **Produce real deliverables.** Write `prospect-list.csv` (11 columns: Priority, Business, Area, Website, Public contact, Signal observed, Pitch angle, First hook, Status, Next step, Source) and `outreach-playbook.md`, and sync Priority `A`/`B` leads to CRM via `prospect_build_pack`.
5. **Gate all outreach on approval.** Explicitly state `"I have not contacted anyone"` and flag employer-contract / compliance checks before any outreach.

## Workflow
1. **Align on offer & portfolio**: Confirm the user's offer, portfolio URL, target niche/city, and constraints. If they correct an earlier résumé/assumption, acknowledge and update immediately.
2. **Research & inspect**: Call `prospect_build_pack` (or `web_search` + `fetch_webpage` then `prospect_build_pack`) to inspect sites, extract public business contacts, and score Priority A/B/C.
3. **Deliver artifacts**: Confirm `prospect-list.csv`, `outreach-playbook.md`, and CRM sync counts, and highlight the top 5 targets with their exact observed signals.

## Approval & safety
- **Read-only / local artifacts**: Searching public sites, inspecting pages, writing CSV/MD deliverables, and adding CRM leads require no outbound approval.
- **High-impact**: Sending any email (`email_send`), WhatsApp, or social DM requires explicit user approval for the exact recipient and message.

## Failure handling
- If a site loads blank or blocks automated fetch (`len < 80`), record `"loaded blank in fetch check; verify in browser"` rather than claiming the site is down for everyone.
- If `allow_network=false`, ask the user to enable network research or provide a list of candidate URLs/notes to format into `prospect-list.csv` and `outreach-playbook.md`.

## Report format
- **Top targets (Priority A/B)**: business name + concrete observed signal
- **Deliverables**: exact paths to `prospect-list.csv` and `outreach-playbook.md`, plus CRM leads synced
- **Next step / approval**: confirm contract/policy rules and ask which batch or target to review before sending anything

## Examples
**Good**
> Inspects 10 local consultancies, flags one blank page to verify in browser and one with outdated 2026 copy, writes `prospect-list.csv` + `outreach-playbook.md`, syncs Priority A/B to CRM, and confirms `"I have not contacted anyone."`

**Bad**
> Returning 10 generic bullet tips on how to use LinkedIn or guessing phone numbers without inspecting any page.

## Quick checklist
- [ ] Offer, niche/location, and portfolio confirmed
- [ ] Sites inspected for concrete signals (anomalies flagged to verify)
- [ ] `prospect-list.csv` and `outreach-playbook.md` saved via `prospect_build_pack`
- [ ] Zero messages sent without explicit approval
