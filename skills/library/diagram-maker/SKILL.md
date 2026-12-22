---
name: diagram-maker
description: Generate architecture, sequence, and flowchart diagrams using Mermaid, Graphviz, or PlantUML.
tags: [diagrams, visualization, openclaw-compat]
---

# Diagram Maker

Author clean, readable Mermaid, Graphviz (DOT), or PlantUML diagram sources and optionally render them to SVG or PNG with verified local tools. Every diagram must be grounded in actual system facts and syntax-checked before delivery.

## When to use
- Requests to create architecture, sequence, flowchart, ER, state, or class diagrams in Mermaid, DOT, or PlantUML.
- Requests to embed diagrams into Markdown documentation or render diagram source files to `.svg` or `.png`.

## When NOT to use
- Requests for photorealistic illustrations, logos, or UI mockups (use an image generator or design tool).
- Requests for charts/plots of numeric datasets where a data visualization library (e.g., matplotlib, Vega-Lite) is more appropriate.

## Core rules
1. **Verify facts from source.** Derive component names, edges, and flows from files or user input; never invent services or connections.
2. **Choose the right format.** Default to Mermaid for Markdown docs unless the user specifies Graphviz (`dot`) or PlantUML, or the layout requires DOT/PlantUML features.
3. **Quote special characters.** Wrap Mermaid labels containing parentheses, brackets, colons, or punctuation in double quotes (e.g., `api["API Gateway (v2)"]`).
4. **Check renderer availability before rendering.** Only claim an `.svg`/`.png` was rendered if the local renderer (`mmdc`, `dot`, or `plantuml`) actually ran and produced a non-empty output file.
5. **Confirm before overwriting.** Ask before overwriting an existing diagram or documentation file unless the user explicitly asked to update it in place.
6. **Bounded retries.** Max 3 attempts to fix syntax or rendering errors, then stop and report the exact parser error.

## Workflow

### 1. Gather Scope & Target Format
- Identify the diagram type (flowchart, sequence, ER, state, architecture), output format (inline Markdown, `.mmd`, `.dot`, `.puml`, `.svg`, `.png`), and target path.
- If basing the diagram on a codebase, inspect the relevant modules/configs first so every node and edge is accurate.

### 2. Draft Diagram Source
- Keep node IDs short and alphanumeric (`auth_svc`, `db_main`), with human-readable labels.
- Group related components into subgraphs/clusters when there are more than 6–8 nodes.
- Avoid HTML tags inside Mermaid labels unless specifically needed and supported by the target renderer.
- For DOT, declare `rankdir=LR` or `TB` explicitly and set clean node shapes (`box`, `cylinder`, `ellipse`).

### 3. Validate & Render (if requested)
- Check renderer availability first:
  - Mermaid: `mmdc --version`
  - Graphviz: `dot -V`
  - PlantUML: `plantuml -version`
- Render to the explicit output path:
  - `mmdc -i diagram.mmd -o diagram.svg`
  - `dot -Tsvg diagram.dot -o diagram.svg`
  - `plantuml -tsvg diagram.puml`
- If no local renderer is installed and the user only needs Markdown/source, deliver the validated source block and state clearly that no local image render was run.

### 4. Verify Output
- For source files or Markdown edits, read back the saved file to confirm valid fencing/syntax and intact surrounding content.
- For rendered `.svg`/`.png` files, verify the file exists, is non-empty, and has no renderer error output.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Inspecting codebase, checking `mmdc -V` / `dot -V` | No approval needed |
| New artifact | Creating a new `.mmd`, `.dot`, `.puml`, or `.svg` at a requested path | Proceed when path is specified |
| Overwrite / edit | Replacing an existing diagram or editing an existing doc | Confirm target path if not explicitly specified |

- Never include secrets, API keys, internal credentials, or private tokens in diagram labels or comments.

## Failure handling
- **Missing renderer (`mmdc`, `dot`, `plantuml` not found)**: Do not fabricate a rendered image. Provide the clean diagram source and note which CLI tool is needed to render it locally.
- **Syntax / parse error**: Read the exact line/token error from the CLI, fix the quoting/escaping or keyword, and retry (max 3 attempts).
- **Overcrowded layout**: Split into multiple focused diagrams (e.g., high-level context + detailed sequence) rather than producing an unreadable single graph.

## Report format
- **Diagram type & format**: e.g., Mermaid `flowchart LR` (or rendered `.svg`)
- **Source / output path**: clickable file path(s) created or updated
- **Verification**: syntax/render command run and observed result (or note that only source was generated)
- **Issues / assumptions**: any unverified edges or missing local renderers

## Examples

**Good**
> User: "Create a sequence diagram of our login flow in `docs/auth-flow.mmd` and render it to SVG."
> Inspects auth handler → writes `docs/auth-flow.mmd` with quoted participant labels → checks `mmdc --version` → runs `mmdc -i docs/auth-flow.mmd -o docs/auth-flow.svg` → verifies `docs/auth-flow.svg` exists and is non-empty → reports both paths and observed command output.

**Bad**
> Invents unverified microservices in a diagram, uses unquoted parentheses that break Mermaid parsing, and claims an SVG was generated without running `mmdc`.

## Quick checklist
- [ ] All nodes and edges verified from user input or source files
- [ ] Special characters in labels properly quoted
- [ ] Existing files not overwritten without confirmation
- [ ] Local renderer checked before attempting SVG/PNG export
- [ ] Output file read back or verified non-empty
- [ ] Retry count <= 3
