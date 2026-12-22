---
name: nano-pdf
description: Edit, merge, split, and extract pages or text from PDF files using nano-pdf and local PDF tools.
tags: [pdf, documents, openclaw-compat]
---

# Nano PDF

Inspect, extract text/pages from, merge, split, and edit PDF files using `nano-pdf` or local PDF utilities (`pypdf`, `pdfplumber`, `qpdf`, `pdftotext`). Always work on a copy or explicit output path, never clobber source PDFs without approval, and verify the resulting page count and output.

## When to use
- Extracting text, metadata, or specific page ranges from local `.pdf` files.
- Merging multiple PDFs, splitting pages, rotating/reordering pages, or applying edits via `nano-pdf`.

## When NOT to use
- Authoring brand-new Word `.docx` reports or memos from scratch (use `document-writer`).
- Bypassing DRM/encryption or cracking password-protected PDFs without authorization.

## Core rules
1. **Verify tools and input paths first.** Confirm `nano-pdf` (or fallback PDF tool) is installed and all input `.pdf` files exist and are readable.
2. **Never overwrite source PDFs by default.** Write modified, merged, or split PDFs to a new explicit output path unless the user explicitly asks to replace the original.
3. **Use 1-based page numbers clearly.** Confirm page ranges (`1-5`, `3`, etc.) and check total page count before splitting or deleting pages.
4. **Gate destructive/overwrite operations.** Replacing an existing PDF or deleting pages from an original file requires explicit user approval.
5. **Verify the resulting PDF.** After every write/merge/split, check that the output file exists, is non-empty, and has the expected page count or extracted text.
6. **Bounded retries.** Max 3 attempts on tool/syntax errors, then stop and report.

## Workflow

### 1. Check Prerequisites & Inspect Input
- Check `nano-pdf` availability: `nano-pdf --version` (or `nano-pdf --help`).
- If `nano-pdf` is unavailable, check local Python/CLI alternatives (`python -c "import pypdf"`, `qpdf --version`, `pdftotext -v`).
- Verify input PDF exists and inspect page count/metadata (read-only) before modifying.

### 2. Execute Read or Approved PDF Operation
- **Extract text / inspect**:
  - Extract only the requested pages to avoid flooding context.
- **Merge / split / edit**:
  - Confirm exact input order, page ranges, and new output path (e.g., `out/combined.pdf`).
  - Run `nano-pdf` (or approved local tool) targeting the new output path.

### 3. Verify Postcondition
- Confirm the output `.pdf` exists on disk, has non-zero size, and passes a page-count/readability check matching the requested operation (e.g., merging a 3-page and 2-page PDF yields 5 pages).

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Inspecting page count, extracting text/metadata | No approval needed |
| New output PDF | Merging, splitting, or editing into a new file path | Proceed when inputs, page ranges, and output path are clear |
| Overwrite / delete pages in-place | Overwriting an existing `.pdf` or modifying original in place | Explicit user approval required |

- PDFs may contain confidential contracts, financial records, or PII; quote only what the user asked for.

## Failure handling
- **Missing `nano-pdf` and fallback PDF tools**: Stop and report which PDF CLI/library is missing; ask before installing packages.
- **Encrypted / password-protected PDF**: Stop and report that the PDF is encrypted; never attempt to crack or bypass PDF passwords.
- **Invalid page range**: Check actual page count and ask the user to confirm the corrected range (max 3 attempts).

## Report format
- **Input(s)**: source PDF path(s) and page count(s)
- **Operation**: extract, merge, split, or edit performed
- **Output**: clickable output file path (and verified page count / size)
- **Issues**: missing tools, encrypted files, or skipped pages if any

## Examples

**Good**
> User: "Merge `a.pdf` and `b.pdf` into `dist/merged.pdf`."
> Checks `nano-pdf --version` → verifies `a.pdf` (4 pages) and `b.pdf` (6 pages) → runs merge to `dist/merged.pdf` → verifies `dist/merged.pdf` exists and has 10 pages → reports path and page count.

**Bad**
> Overwrites `a.pdf` without asking, guesses page count without checking, or claims text extraction succeeded when `pdftotext` returned empty output on a scanned image PDF.

## Quick checklist
- [ ] `nano-pdf` (or fallback PDF tool) and input paths verified
- [ ] Input page count checked before split/edit
- [ ] Output written to new explicit path (source preserved)
- [ ] Resulting PDF verified non-empty with expected page count
- [ ] Encrypted PDFs not bypassed
- [ ] Retry count <= 3
