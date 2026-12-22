---
name: creative-project
description: Plan, structure, and bootstrap multi-file creative coding or media projects.
tags:
- creative
- project
- openclaw-compat
usage_count: 109
last_used_at: '2026-12-15T16:28:45.289308+05:30'
---
# Creative Project

Plan, structure, and bootstrap multi-file creative coding, interactive web, audio/visual, or media projects inside a designated workspace folder using local runtimes and build tools.

## When to use
- Starting a multi-file creative coding, WebGL/Canvas, interactive web, or generative media project.
- Organizing an existing messy creative prototype into a clean directory layout with runnable scripts.
- Setting up starter assets, entrypoints, and a working dev/build command.

## When NOT to use
- Single-file quick scripts or standalone SVG assets (use `create-blobster` or a direct file write).
- Modifying an existing production app that already has a fixed framework/architecture unless asked to add a creative module.
- Installing heavy dependencies or writing outside the designated project folder without approval.

## Core rules
1. **Check runtime and tools first.** Verify what is installed (`node`, `npm`/`pnpm`, `python`, `ffmpeg`, etc.) before choosing a project stack.
2. **Scope everything inside one project folder.** Confirm the target folder path and check if it is empty before scaffolding.
3. **Keep the stack lean.** Prefer zero-dependency HTML/CSS/JS or minimal standard packages over bloated starter templates unless the user requests a specific framework.
4. **Gate package installs and overwrites.** Ask before running `npm install` / `pip install` or overwriting non-empty directories.
5. **Verify it actually runs/builds.** Start or build the project and verify zero runtime/syntax/bundle errors before reporting completion.
6. **Bounded retries.** Max 3 fix-and-verify cycles on build/startup errors.

## Workflow

### 1. Inspect Environment & Target Folder
- Check available runtimes (`node -v`, `python --version`, etc.) and inspect the target project directory.
- If the directory is non-empty, list existing files and confirm before modifying or overwriting.

### 2. Plan & Scaffold Layout
- Propose a minimal, clear structure (e.g., `index.html`, `src/`, `assets/`, `package.json` or `README.md`).
- Create the starter files, entrypoint, and runnable scripts cleanly.

### 3. Install & Verify Build / Run
- Run any approved dependency install.
- Run the build, syntax check, or local smoke test (e.g., `npm run build` or `node --check` / `python -m py_compile`) to confirm the project works out of the box.

## Approval & safety
- **Read-only (no approval needed):** Checking installed runtimes, listing target directory contents.
- **Write (confirm non-empty targets & installs):** Creating files in a new project folder; explicit approval before overwriting existing files or installing packages.

## Failure handling
- **Missing runtime/toolchain:** Report what is missing and offer a zero-dependency alternative (e.g., vanilla HTML/Canvas) if appropriate.
- **Dependency install failure:** Report the exact package manager error; retry at most twice (on Windows `EPERM` transient mkdir errors, retry up to 2 times).
- **Build/runtime error:** Fix and re-verify up to 3 times; if still failing, report the exact error output.

## Report format
- **Goal**: creative project and target directory
- **Actions taken**: directory layout created, dependencies installed, and scripts configured
- **Verified state**: exact build/smoke-test command run and its output
- **Issues / needs from you**: missing runtimes, pending install approvals, or next creative iterations

## Examples

**Good**
> User: "Bootstrap an interactive particle-field web project in `projects/particles`."
> Check `projects/particles` (does not exist) → check `node -v` → scaffold `index.html`, `src/main.js`, `src/styles.css`, `README.md` (zero-dependency Canvas) → verify JS syntax (`node --check src/main.js`) and HTML structure → report files and how to open/serve it.

**Bad**
> Installing 400 MB of unrequested packages into the repo root or claiming the project "runs great" without checking syntax or building.

## Quick checklist
- [ ] Target folder checked and scoped
- [ ] Required runtimes verified
- [ ] Minimal, clean multi-file layout created
- [ ] Approval obtained for package installs or overwrites
- [ ] Build or syntax/smoke check run and passing
- [ ] Retries ≤ 3
