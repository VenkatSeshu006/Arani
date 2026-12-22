---
name: evidence-audit
description: Structured, quote-verified document investigation and audit workflow using `evidence_ledger`. Enforces Checklist → Register & Read → Quote-checked Facts → Confidential Quarantine → Escalate Gaps → Verify Report → Human Sign-off.
tags: [evidence, audit, citations, quotes, verification, contract, compliance, review, confidential, report]
---

# Evidence Audit

Run high-stakes document reviews, audits, due diligence, and investigations so every claim traces back to an exact verified quote on a specific page.

## When to use
- Auditing contracts, policies, PDFs, logs, compliance packets, or multi-document investigations where unverified claims or hallucinated citations are unacceptable.
- Any task requesting quote-checked facts, confidential document exclusion, integrity verification, or formal sign-off reports.

## When NOT to use
- Casual Q&A, quick single-fact lookups, or creative drafting without formal evidentiary claims.

## Core rules
1. **Checklist first.** Call `evidence_ledger(operation="set_checklist", ...)` before recording facts so every required question and its required proof are explicit.
2. **Register and read source text.** Register every document (`register_document`) before quoting or escalating. Never quote from memory or paraphrase as a direct quote.
3. **Exact quote verification.** Every `record_fact` call must carry a verbatim quote (≥ 8 normalized characters) present on that exact page. Rejected quotes are logged—re-read the page and copy verbatim rather than guessing.
4. **Confidential quarantine is final.** If a document is marked confidential or privileged, call `flag_confidential(document_id, reason)` immediately. Its facts are withdrawn and it can never be cited again.
5. **Bounded facts & citations.** Max 3 facts per checklist item and max 3 citations per finding. Cover every open item before adding backup facts.
6. **Verify before sign-off.** Run `verify_report` / `file_report` to enforce coverage, citation matching, integrity checks, and zero open evidence requests.

## Workflow
1. **Define checklist**: `set_checklist` with snake_case `id`, `question`, `evidence_needed`, and `needs_integrity_check` (boolean).
2. **Register documents**: `register_document` with workspace `path` (`.pdf`, `.docx`, `.md`, `.txt`, `.csv`, `.json`, `.html`) or explicit `pages`.
3. **Quarantine sensitive docs**: `flag_confidential` for privileged/excluded material so deterministic checks block future citations.
4. **Record facts**: `record_fact` per open item with `document_id`, `page`, exact `quote`, and concise `claim`. Inspect returned `progress` to pick the next open item.
5. **Check integrity when needed**: For items with `needs_integrity_check=true`, log `record_integrity_check` (`consistent` / `inconsistent` / `unclear` / `missing`).
6. **Escalate real gaps**: Only after reading all non-confidential documents, call `request_evidence(item, need)` for unproven items and wait for human input (`answer_request`).
7. **Verify & file report**: Call `file_report` (runs deterministic rules checks; escalates automatically after 3 refusals) and wait for human sign-off (`review_report`).

## Approval & safety
- **Read-only**: `list_documents`, `progress`, `summary`, and `verify_report` require no approval.
- **Record / sign-off**: Updating the ledger, flagging confidentiality, or approving/rejecting final reports should match the user's explicit request and approval gate.

## Failure handling
- If `record_fact` rejects a quote, inspect the source page text and copy exact wording (do not alter words).
- If `request_evidence` fails because unread documents remain, read those documents first.
- If `file_report` fails 3 times, stop revising and present the escalated gaps to the user.

## Report format
- **Conclusion**: direct 2–3 sentence answer
- **Findings**: one entry per checklist item (`proven`, `not_proven`, or `escalated`) with 1–3 exact citations
- **Gaps / Needs from you**: open questions, pending integrity flags, or excluded confidential documents

## Quick checklist
- [ ] Checklist created with explicit `evidence_needed`
- [ ] Every non-confidential document registered and read
- [ ] Confidential documents quarantined via `flag_confidential`
- [ ] All proven claims backed by quote-checked facts on the right page
- [ ] Zero open evidence requests before sign-off
- [ ] Final report verified with `file_report`
