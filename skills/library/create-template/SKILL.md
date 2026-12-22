---
name: create-template
description: Scaffold reusable project, document, or skill templates in the workspace.
tags: [templates, scaffolding, openclaw-compat]
---

# Create Template

Design and scaffold reusable, parameterized templates for projects, code modules, documents, or `SKILL.md` files in the workspace while matching existing repository conventions.

## When to use
- Creating a reusable starter template (project boilerplate, config template, PR/doc template, or skill template).
- Extracting a repeated file structure into a parameterized template directory.
- Scaffolding a new item from an existing template convention in the repo.

## When NOT to use
- One-off edits to an existing file that don't need parameterization.
- Overwriting existing templates or project files without explicit user approval.
- Adding unnecessary abstraction or placeholder boilerplate nobody asked for.

## Core rules
1. **Inspect existing conventions first.** Check the repo's existing templates, naming patterns, and placeholder syntax (e.g., `{{var}}`, `<PLACEHOLDER>`, or CLI template format) before writing.
2. **Keep templates minimal and usable.** Include only the files, variables, and sections actually needed—avoid speculative "just in case" boilerplate.
3. **Document every placeholder.** Clearly list required variables/placeholders and default values (either inline or in a short README/header).
4. **Never overwrite existing files silently.** Check if target paths already exist and ask before replacing them.
5. **Validate the scaffolded output.** Test-render or syntax-check template files (YAML/JSON/Markdown/code) to ensure there are no broken delimiters or invalid syntax.
6. **Bounded retries.** Max 3 attempts if validation or test-rendering fails.

## Workflow

### 1. Inspect Target & Conventions
- List the target directory and check any sibling templates to match directory layout, naming, and placeholder conventions.
- Confirm the exact template scope, target path, and required parameters with the user if ambiguous.

### 2. Draft & Write Template Files
- Create the minimal set of template files with clean, consistent placeholder names.
- Include a concise usage note showing what placeholders to fill in and how to instantiate the template.

### 3. Verify Postcondition
- Confirm all created files exist at the expected paths.
- Validate syntax of static config/frontmatter (e.g., YAML frontmatter, JSON, or script syntax) and verify placeholders are consistent across files.

## Approval & safety
- **Read-only (no approval needed):** Inspecting directories, reading existing templates and conventions.
- **Write (confirm overwrites):** Creating new template files at the requested path; ask explicitly before overwriting or deleting existing templates.
- Never embed real secrets, tokens, or personal data in template examples—use obvious dummy placeholders like `YOUR_API_KEY`.

## Failure handling
- **Target path already exists:** Stop and ask whether to overwrite, write to a new name, or merge.
- **Unclear template engine/syntax:** Default to plain `{{VARIABLE}}` placeholders (or repo convention) and state the choice.
- **Validation error:** Fix syntax/delimiter mismatches and re-check (max 3 attempts).

## Report format
- **Goal**: template requested and target location
- **Actions taken**: conventions inspected and template files created
- **Verified state**: file paths, placeholder list, and syntax/structure checks passed
- **Issues / needs from you**: overwrite confirmations or optional parameters to add

## Examples

**Good**
> User: "Create a reusable ADR markdown template in `docs/templates/adr.md`."
> Inspect `docs/` for existing templates → none found → create `docs/templates/adr.md` with Status, Context, Decision, Consequences sections and `{{DATE}}` / `{{TITLE}}` placeholders → verify file exists and Markdown headings are clean → report path.

**Bad**
> Creating 12 nested boilerplate files with unused CI configs and overwriting `docs/README.md` without checking.

## Quick checklist
- [ ] Existing repo template conventions inspected
- [ ] Minimal, clean file set with documented placeholders
- [ ] No real secrets or credentials in template examples
- [ ] Target paths checked to prevent silent overwrites
- [ ] Syntax and placeholder consistency verified
- [ ] Retries ≤ 3
