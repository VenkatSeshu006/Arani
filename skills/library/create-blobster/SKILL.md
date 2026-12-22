---
name: create-blobster
description: Scaffold and generate custom Blobster visual assets, characters, or interactive scenes.
tags: [creative, generator, openclaw-compat]
---

# Create Blobster

Design and generate custom Blobster visual assets, SVGs, sprites, or interactive HTML/Canvas scenes using workspace file tools, Python/Node generators, or available image/creative plugins.

## When to use
- Creating Blobster character variations, stickers, icons, or SVG illustrations.
- Building an interactive Blobster web scene (HTML5 Canvas, SVG, or CSS animation).
- Scaffolding a generator script that outputs deterministic Blobster assets to the workspace.

## When NOT to use
- Editing unrelated production app UI (use `astryx` or standard frontend skills).
- Overwriting existing project assets without checking the target path and confirming.
- Claiming an image or SVG renders cleanly without validating the generated file.

## Core rules
1. **Check target path and existing assets first.** Inspect the destination directory so you follow existing naming/format conventions and avoid accidental overwrites.
2. **Clarify format and constraints.** Confirm whether the user wants SVG, PNG, animated HTML/Canvas, or a generator script (default to clean standalone SVG or HTML when unspecified).
3. **Keep assets self-contained and valid.** Generated SVGs must have explicit `viewBox`, valid XML tags, and clean color palettes; HTML scenes must run without broken external CDN dependencies unless requested.
4. **Gate overwrites and external tool calls.** Ask before replacing existing files or installing heavy rendering packages.
5. **Verify generated output.** Validate SVG/XML syntax or run the generator script and confirm every output file exists and is non-empty.
6. **Bounded retries.** Max 3 fix-and-verify cycles if a generator script or validator fails.

## Workflow

### 1. Inspect Destination & Tooling
- Check the target output directory in the workspace and see if a generator script or asset naming pattern already exists.
- Confirm available tooling (e.g., `node`, `python`, or `image-generator` if raster PNGs are requested).

### 2. Design & Generate Asset
- Choose the smallest clean format for the request:
  - **Vector / icons / stickers:** Write a clean, parameterized SVG (with `viewBox`, semantic `<g>` layers, and accessible `<title>`).
  - **Interactive scene:** Write a self-contained HTML/CSS/JS Canvas or SVG scene.
  - **Batch variations:** Write a small deterministic script (Python/Node) and run it to output the assets.

### 3. Verify Postcondition
- Confirm every generated file exists on disk and is non-empty.
- Validate XML/SVG well-formedness (or run `node --check` / Python syntax check on any script) and confirm no broken asset paths.

## Approval & safety
- **Read-only (no approval needed):** Inspecting directories, reading existing asset specs.
- **Write (confirm if overwriting):** Creating new SVG/HTML/script files in an explicit workspace folder; ask before overwriting existing files or installing new packages.

## Failure handling
- **Missing runtime/library (e.g., Pillow/Sharp):** Fall back to pure-stdlib SVG generation or ask before installing a dependency.
- **Invalid SVG/script error:** Fix syntax and re-validate (max 3 attempts); report exact error if still failing.
- **Ambiguous style/format:** Produce a clean default (e.g., standalone SVG) and note what can be customized.

## Report format
- **Goal**: Blobster asset or scene requested
- **Actions taken**: files/scripts created and commands run
- **Verified state**: output file paths, file sizes, and validation checks passed
- **Issues / needs from you**: format preferences or visual tweaks desired

## Examples

**Good**
> User: "Create a cheerful space-helmet Blobster SVG in `assets/blobster-space.svg`."
> Check `assets/` doesn't already have `blobster-space.svg` → write valid SVG with `viewBox="0 0 256 256"` and `<title>` → validate XML well-formedness → report path and size.

**Bad**
> Writing a broken `<svg>` missing `viewBox` and closing tags, or overwriting `assets/logo.svg` without checking.

## Quick checklist
- [ ] Target directory checked for existing files/conventions
- [ ] Format (SVG / HTML / PNG / script) matched to request
- [ ] Generated files are self-contained and valid
- [ ] Output files verified non-empty and syntax-checked
- [ ] Retries ≤ 3
