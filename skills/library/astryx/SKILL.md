---
name: astryx
description: Astryx, a design system and UI library, is available on this computer
  through the astryx command; use it when building or changing UI, choosing components,
  layout, styling or theming, working with a design system, or in any project that
  depends on @astryxdesign packages or mentions Astryx.
tags:
- design-system
- ui
- react
- stylex
- astryx
usage_count: 4
last_used_at: '2026-12-07T22:12:01.533238+05:30'
---
# Astryx

Build and update React + StyleX UI using the Astryx design system (`@astryxdesign/core`, `@astryxdesign/cli`, and the `astryx` / `astryx_cli` command). Always start pages from an Astryx template and look up component props via `astryx` rather than guessing APIs or writing raw HTML/CSS.

## When to use
- Building, styling, or modifying UI in a project that uses `@astryxdesign/*` packages or mentions Astryx.
- Choosing Astryx components, tokens, themes, or page/block templates.
- Bootstrapping a new Astryx-based UI project when requested.

## When NOT to use
- Existing apps using a different UI stack (e.g., Tailwind/shadcn/MUI) unless the user explicitly asks to adopt or migrate to Astryx.
- Pure backend, CLI, or non-UI tasks.

## Core rules
1. **Follow project-local Astryx docs first.** If the project has an `astryx-project` skill or an Astryx section in `AGENTS.md` / `CLAUDE.md`, follow it—it reflects the project's pinned version.
2. **Look up via `astryx` CLI, not package internals.** Use `astryx search`, `astryx component <Name>`, and `astryx docs <topic>` instead of reading `node_modules` files.
3. **Start every page from a template.** Never build a page from scratch; run `astryx build "<idea>"` and scaffold with `astryx template <name> <path>`.
4. **Respect Astryx prop conventions.** Buttons, badges, tokens, and tabs take text in `label` (`Text`, `Heading`, and `Link` take `children`); booleans start with `is` or `has` (`isOpen`, `isDisabled`); inputs take `value` and `onChange`.
5. **No raw styling escape hatches.** Replace any raw `<div>`/`<span>`, imported `.css`/`@apply`, or hardcoded `#hex`/`px` values with Astryx components and design tokens.
6. **Verify with a real build.** Re-read every edited file, run the project build, and deliver the verified build—not a description.

## Workflow

### 1. Check Project & CLI Setup
- Check if `astryx` (or `astryx_cli`) is available and whether `package.json` already depends on `@astryxdesign/core`.
- **New project:** Add `@astryxdesign/core` and `@astryxdesign/cli`, then run `astryx init`.
- **Existing Astryx project missing CLI:** Add `@astryxdesign/cli` pinned to the exact same version as `@astryxdesign/core` (no `^` or `~`).

### 2. Discover Template & Components
- Run `astryx build "<what the page is for>"` to identify the recommended template and any missing parts.
- Run `astryx search "<query>"` for components, tokens, or docs.
- Run `astryx component <Name>` to inspect exact props before using any component, and `astryx template <Block>` for block examples.

### 3. Scaffold & Implement
- Scaffold the page with `astryx template <name> <path>`; preserve its frame, gap, and padding while replacing placeholder content.
- Compose missing sections using Astryx components and design tokens.

### 4. Audit & Build Verification
- Re-read each modified file to ensure zero raw `<div>`/`<span>`, `.css`/`@apply`, or hardcoded `#hex`/`px` values remain.
- Run the project build/typecheck command (e.g., `npm run build` / `pnpm build`) and confirm zero errors.

## Approval & safety
- **Read-only (no approval needed):** `astryx search`, `astryx component`, `astryx docs`, `astryx build`.
- **Write (confirm scope in existing repos):** `astryx init`, `astryx template`, installing `@astryxdesign/*` packages, or modifying existing app pages.
- Do not overwrite an existing project's UI framework without explicit user approval.

## Failure handling
- **`astryx` command missing:** Check local `npx astryx` or `astryx_cli` tool; if neither exists, report the missing CLI and offer to install `@astryxdesign/cli`.
- **Version mismatch:** Pin `@astryxdesign/cli` to match `@astryxdesign/core` before running `astryx` commands.
- **Build or prop errors:** Re-run `astryx component <Name>` to verify exact prop names/types; max 3 fix-and-rebuild attempts before stopping to report the compiler error.

## Report format
- **Goal**: UI page or component requested
- **Actions taken**: `astryx` lookups, templates scaffolded, and files created/edited
- **Verified state**: audit check (no raw HTML/CSS/hex) and build command result
- **Issues / needs from you**: missing dependencies, version mismatches, or unresolved build errors

## Examples

**Good**
> User: "Build a settings page with Astryx."
> Run `astryx build "settings page"` → `astryx template settings src/pages/Settings.tsx` → inspect `Button` and `TextInput` via `astryx component` → replace content using `label`, `value`, `onChange`, and tokens → re-read file → run `npm run build` → report passing build.

**Bad**
> Writing `<div style={{ color: '#333', padding: '16px' }}><button>Save</button></div>` from memory without running `astryx build`, `astryx component`, or building the project.

## Quick checklist
- [ ] Checked project-local Astryx docs and `@astryxdesign/core` version
- [ ] Started from `astryx build` + `astryx template`
- [ ] Verified component props via `astryx component <Name>`
- [ ] Zero raw `<div>`/`<span>`, `.css`/`@apply`, or hardcoded `#hex`/`px`
- [ ] Project build executed and verified passing
- [ ] Retries ≤ 3
