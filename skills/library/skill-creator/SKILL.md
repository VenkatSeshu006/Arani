---
name: skill-creator
description: Design, scaffold, validate, and package new Arani SKILL.md definitions and skill bundles.
tags: [skills, authoring, openclaw-compat]
---

# Skill Creator

Design, scaffold, and validate Arani skills under `skills/library/<name>/SKILL.md` so they are discoverable, concise, and safe. Every new or updated skill must pass `SkillLoader` discovery and security scanning before being reported as ready.

## When to use
- Creating a new skill in `skills/library/<name>/SKILL.md`.
- Upgrading, refactoring, or auditing an existing `SKILL.md` for structure, clarity, or frontmatter compliance.
- Packaging a reusable workflow or CLI integration as a skill bundle.

## When NOT to use
- One-off tasks that do not need a reusable skill definition.
- Editing runtime Python code unrelated to skill loading or authoring.

## Core rules
1. **Check existing skills first.** Inspect `skills/library/` to avoid duplicating an existing skill or colliding on `name`.
2. **Valid YAML frontmatter is mandatory.** Every `SKILL.md` must start with `---` and define at least `name`, `description`, and `tags` (lowercase kebab-case `name` matching its directory).
3. **Keep bodies under 9,000 characters.** Hard limit in the loader/scanner is 12,000 characters; stay concise and operational.
4. **No generic filler.** Reference real tools, CLI flags, environment variables, or verification commands specific to the skill.
5. **Zero untrusted-text hits.** Never include phrasing that resembles instruction hijacking or policy bypasses.
6. **Verify discovery.** Always run `SkillLoader().discover()` (or the repo's skill validation test) after editing.

## Workflow

### 1. Audit & Scope
- List `skills/library/` to confirm the target `<name>` does not duplicate an existing skill.
- Read any related skills or reference templates (e.g., `skills/library/skydive-desktop-steer/SKILL.md`).
- Define the exact tools, CLIs, credentials, and platforms the skill targets.

### 2. Draft Frontmatter & Body
- Preserve existing metadata fields (`usage_count`, `last_used_at`) when updating an existing skill.
- Structure the body with:
  - `# <Title>` + 1-2 sentence mission
  - `## When to use` and `## When NOT to use`
  - `## Core rules`
  - `## Workflow`
  - `## Approval & safety`
  - `## Failure handling`
  - `## Report format`
  - `## Examples` (**Good** vs **Bad**)
  - `## Quick checklist`

### 3. Validate & Verify
- Check character count of the body (must be < 9,000 characters).
- Run `python -c "from skills.loader import SkillLoader; print(len(SkillLoader().discover()))"` (or the project's actual `SkillLoader` import path) to verify YAML parsing and discovery.
- If `scan_untrusted_text` is available in the codebase, run it against the new `SKILL.md` and confirm 0 hits.

## Approval & safety
- **Read-only**: listing `skills/library/`, reading existing skills, running `SkillLoader().discover()` and `scan_untrusted_text` require no approval.
- **Write**: creating or overwriting `skills/library/<name>/SKILL.md` inside the workspace is allowed for the task; ask before deleting existing skills or modifying loader code.
- **Secrets**: never embed real API keys, tokens, or personal data in `SKILL.md` examples—use placeholder env var names like `TRELLO_API_KEY`.

## Failure handling
- **YAML parse error**: fix unquoted colons or invalid indentation in frontmatter; re-run discovery (max 3 attempts).
- **Character limit exceeded**: tighten prose, remove redundant bullets, and keep examples to 1-2 lines each.
- **Scanner hit**: rewrite any flagged imperative phrasing into neutral operational rules and re-scan.

## Report format
- **Skill**: name and file path
- **Frontmatter**: confirmed fields (`name`, `description`, `tags`)
- **Size**: body character count
- **Verification**: exact `SkillLoader` / scanner check run and observed result

## Examples

**Good**
> Checked `skills/library/` (no `foo` skill found). Created `skills/library/foo/SKILL.md` with valid YAML frontmatter, concrete `foo-cli` commands, 4,200-char body. Verified `SkillLoader().discover()` includes `foo` and `scan_untrusted_text` returns 0 hits.

**Bad (do not do this)**
> Wrote a generic `SKILL.md` with no frontmatter tags, 14,000 characters of filler, and reported "Done" without running `SkillLoader().discover()`.

## Quick checklist
- [ ] No duplicate skill name in `skills/library/`
- [ ] Valid YAML frontmatter (`name`, `description`, `tags`)
- [ ] Body under 9,000 characters
- [ ] Concrete tools/commands, no generic filler
- [ ] `SkillLoader` discovery verified
- [ ] `scan_untrusted_text` returns 0 hits
