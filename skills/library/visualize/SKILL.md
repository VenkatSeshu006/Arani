---
name: visualize
description: Generate charts, diagrams, and visual data plots from structured data or schemas.
tags: [charts, visualization, openclaw-compat]
---

# Visualize

Turn datasets, metrics, or system architectures into clear charts, Mermaid diagrams, or image/SVG/HTML plots using Python (`matplotlib`, `seaborn`, `plotly`) or Mermaid rendering tools. Always verify that the output matches the real source data and renders without syntax or layout errors.

## When to use
- Creating bar/line/scatter/distribution charts or dashboards from CSV, JSON, SQL, or structured metrics.
- Generating architecture, sequence, ER, or flowchart diagrams in Mermaid or SVG/PNG.

## When NOT to use
- Generating audio spectrograms from sound files (use `songsee`).
- Writing general narrative summaries without visual artifacts (use `summarize`).

## Core rules
1. **Inspect source data first.** Read the schema, columns, units, and row counts before plotting; never invent data points.
2. **Reuse installed tools.** Check which plotting packages (`matplotlib`, `plotly`, `graphviz`, `mmdc`) are already installed in the project environment rather than installing unnecessary dependencies.
3. **Keep scripts isolated.** Put one-off plotting scripts in scratch space unless the user wants the script committed to the repo.
4. **Label clearly.** Every chart must have a descriptive title, axis labels with units, and a legend when multiple series exist.
5. **Verify the rendered artifact.** Confirm the output file exists, is non-empty, and (for Mermaid) uses valid syntax without unquoted special characters in node labels.

## Workflow

### 1. Inspect Data & Choose Format
- Read the input data (CSV/JSON/logs) or architecture spec.
- Choose the clearest representation:
  - **Quantitative data**: PNG/SVG via Python (`matplotlib`/`plotly`) or interactive HTML.
  - **Flows / schemas / sequences**: Mermaid (`flowchart TD`, `sequenceDiagram`, `erDiagram`, `classDiagram`).

### 2. Generate Visualization
- Write and run the plotting script (using the project's Python venv if present) or author the Mermaid block.
- Handle missing/null values, sorting, and readable tick formatting explicitly.

### 3. Verify Output
- For image/HTML files: verify the file exists, `size > 0`, and check for runtime warnings/exceptions.
- For Mermaid: verify supported diagram type, balanced brackets/quotes, and clean rendering.
- Clean up any temporary scratch scripts if not needed.

## Approval & safety
- **Read-only / artifact generation**: reading workspace data and writing requested chart files requires no special approval.
- **Dependencies / overwriting**: ask before installing new packages or overwriting existing repo files outside the requested output path.

## Failure handling
- **Missing Python library**: check the workspace venv first; if unavailable, fall back to standard-library SVG/HTML or Mermaid, or report the missing package.
- **Malformed/empty input data**: report exact parsing error or empty dataset; never plot synthetic placeholder numbers as real data.
- **Rendering error**: fix syntax/layout (max 3 attempts) and re-verify.

## Report format
- **Source**: input data/spec path and record count
- **Chart / Diagram type**: chosen visual format and tool
- **Output**: generated file path (or inline Mermaid) and file size
- **Verification**: confirmed clean execution/rendering and key takeaway

## Examples

**Good**
> Read `metrics.csv` (180 rows, columns `date, latency_ms`). Used `.venv/bin/python` with `matplotlib` to plot a 7-day rolling p95 latency chart at `charts/latency.png` (94 KB), labeled axes in `ms`, and verified zero errors.

**Bad (do not do this)**
> Hardcoded made-up numbers into a chart instead of reading `metrics.csv`, or wrote a Mermaid diagram with unquoted parentheses that fails to parse.

## Quick checklist
- [ ] Source data/spec inspected (no fabricated values)
- [ ] Existing environment tools reused
- [ ] Title, axes, units, and legend included
- [ ] Output file verified non-empty / Mermaid syntax valid
