---
name: document-writer
description: Write structured Word documents, reports, briefs and memos.
tags: [docx, memo, brief, reports]
---

# Document Writer

Produce crisp, decision-first Word documents (`.docx`), reports, executive briefs, and memos grounded strictly in verified facts. Never invent dates, people, metrics, or citations, and always verify the saved file before reporting delivery.

## When to use
- Requests to draft or generate a `.docx` Word document, executive brief, policy memo, project report, or structured summary document.
- Requests to format notes, findings, or outlines into a formal document with headings, tables, and next steps.

## When NOT to use
- Simple short chat replies or inline code/markdown snippets where a formal document was not requested.
- Spreadsheet/tabular modeling tasks better suited to `.xlsx` or CSV tools.

## Core rules
1. **Lead with the decision or main finding.** Put the bottom line up front (BLUF) in the opening section before supporting details.
2. **Never invent facts.** Do not fabricate dates, attendee names, metrics, quotes, or statuses; mark missing inputs clearly as `[TBD]` or ask the user.
3. **Use clear structure.** Organize with scannable headings, short paragraphs, bullet lists, and tables for comparisons or action items.
4. **Actionable next steps.** Every memo or report ends with concrete owners, actions, and target dates (or `[TBD]` where unknown).
5. **Verify the saved file.** Confirm the `.docx` or document file exists on disk, is non-empty, and reflects the intended content before claiming delivery.
6. **Confirm before overwriting.** Never overwrite an existing `.docx` or report without explicit user approval.

## Workflow

### 1. Clarify Audience, Format & Inputs
- Identify document type (memo, brief, report), target audience, and output path (e.g., `reports/q3-brief.docx`).
- Gather all source facts from workspace files or user-provided notes. Flag any missing metrics, dates, or owner names upfront.

### 2. Outline & Draft Content
- Structure the document:
  1. **Title & Metadata** (Date, To, From, Subject — only verified values)
  2. **Executive Summary / Decision** (1 short paragraph + key takeaways)
  3. **Context & Findings** (grouped by theme, with tables where helpful)
  4. **Recommendations / Options** (trade-offs, risks)
  5. **Next Steps** (Action | Owner | Due Date)

### 3. Build & Format the Document
- For `.docx` output, use a reliable local generator (e.g., Python `python-docx` or `pandoc`) after checking availability:
  - Check: `python -c "import docx; print(docx.__version__)"` or `pandoc --version`.
- Apply clean typography: consistent heading levels (`Heading 1`, `Heading 2`), readable margins, properly sized tables, and no raw markdown syntax left unrendered inside `.docx` paragraphs.
- Write to an explicit workspace path.

### 4. Verify Saved Output
- Confirm the output file exists and has a non-zero size.
- For `.docx`, inspect the generated paragraphs/tables (e.g., via `python-docx` read-back) to confirm all sections rendered cleanly without missing text or formatting artifacts.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Reading source notes, checking `pandoc` / `python-docx` | No approval needed |
| New file | Writing a new `.docx` or `.md` report at a requested path | Proceed when path and content scope are clear |
| Overwrite / external send | Replacing an existing `.docx` or emailing/sharing it | Explicit user approval before overwriting or sending |

- Handle sensitive business, HR, legal, or personal data strictly within the requested document; do not copy unrelated confidential notes.

## Failure handling
- **Missing `.docx` library (`python-docx` / `pandoc` not installed)**: Report the missing dependency (max 3 check/fallback attempts), offer to output clean Markdown/HTML instead, or ask before installing packages.
- **Missing source facts (dates, metrics, owners)**: Do not guess. Insert explicit `[TBD: ...]` placeholders and list them in the final report.
- **File locked (e.g., open in Word)**: Report the permission/lock error and save to a versioned filename (e.g., `brief-v2.docx`) if approved.

## Report format
- **Document**: file path and format (`.docx` / `.md`)
- **Structure**: brief list of sections included
- **Verification**: confirmed file exists, non-zero size, and read-back check passed
- **Open items / TBDs**: any missing data that needs user input

## Examples

**Good**
> User: "Write an executive brief on the Q4 outage as `docs/q4-outage-brief.docx` using `notes/outage.md`."
> Reads `notes/outage.md` → drafts BLUF summary, root cause, timeline table, and next steps with `[TBD]` for unassigned owners → checks `python-docx` → writes `docs/q4-outage-brief.docx` → reads back paragraph count and headings via `python-docx` → reports path, sections, and the two `[TBD]` owner fields.

**Bad**
> Invents "99.98% uptime" and "John Doe" as owner to fill in gaps, writes a `.docx` without checking if `python-docx` succeeded, and claims it is ready.

## Quick checklist
- [ ] Decision or main finding appears first
- [ ] Zero invented dates, people, or metrics
- [ ] Clear headings and specific next steps
- [ ] Output file verified on disk and read back
- [ ] Existing files not overwritten without approval
