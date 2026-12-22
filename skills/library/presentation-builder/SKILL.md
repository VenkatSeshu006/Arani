---
name: presentation-builder
description: Plan PowerPoint presentations and slide decks.
tags: [powerpoint, pptx, ppt, slides, presentation, presentations, deck, slideshow]
---

# Presentation Builder

Plan and build clear, decision-oriented PowerPoint presentations (`.pptx`) and slide decks. Every slide must carry one distinct claim backed by verified evidence—never invent figures, citations, or chart data.

## When to use
- Planning a presentation outline, storyboard, or slide-by-slide structure.
- Generating or editing `.pptx` slide decks (e.g., via `python-pptx` or structured deck scripts) and verifying layout.

## When NOT to use
- Long-form technical specs, prose reports, or API documentation (use Markdown/docs instead).
- Fabricating metrics or financial projections that the user has not supplied.

## Core rules
1. **Define audience and decision first.** Clarify who is in the room and what decision or action the deck must drive before drafting slides.
2. **One claim per slide.** Give each slide an action title (a complete takeaway, not a vague topic label) supported by concise evidence.
3. **Never invent figures.** Every number, percentage, date, and quote must come from user-provided sources, workspace files, or verified tool output. Mark placeholders explicitly as `[TBD]` if data is missing.
4. **Gate file overwrites.** Confirm the output `.pptx` path before overwriting an existing presentation.
5. **Verify saved decks.** For any generated `.pptx`, verify slide count, non-empty text, and visual/layout integrity (no clipped text or overlapping shapes).
6. **Bounded retries.** Max 3 attempts to fix layout or rendering script errors before reporting.

## Workflow

### 1. Clarify Audience, Decision & Sources
- Confirm audience, target slide count/duration, and the core decision or takeaway.
- Gather all source numbers, charts, and facts from provided files or user input; flag any missing data upfront.

### 2. Outline Slide Storyboard
- Draft a slide-by-slide plan: `Slide # | Action Title (Claim) | Supporting Evidence / Visual | Speaker Note`.
- Ensure logical flow (Context -> Problem/Opportunity -> Evidence -> Options/Recommendation -> Next Steps).

### 3. Build `.pptx` (If Requested)
- If generating a `.pptx` file, check whether `python-pptx` (and LibreOffice/PowerPoint for rendering) is available in the environment.
- Use consistent typography, generous margins, high-contrast colors, and concise bullets (<= 10–15 words per bullet, <= 4–5 bullets per slide).

### 4. Verify Postcondition
- For saved `.pptx` files: inspect `Presentation(path).slides` count and slide titles programmatically, and visually inspect rendered slide images if a renderer is available.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only / planning | Draft outline, storyboard, speaker notes in chat | No approval needed |
| File creation | Write new `.pptx` or outline `.md` to workspace | Confirm target filename and scope |
| High-impact | Overwrite existing `.pptx`, pull/publish confidential internal metrics | Explicit user approval every time |

- Never include confidential credentials, PII, or unverified numbers in slides.

## Failure handling
- **Missing data/figures**: Insert `[TBD: <needed metric>]` and list all missing figures in the report; never fabricate numbers.
- **`python-pptx` missing**: Provide the verified slide-by-slide outline/storyboard in Markdown and ask before installing packages.
- **Layout overflow / rendering error**: Shorten text or split dense slides into two (max 3 script iterations).

## Report format
- **Goal**: audience, decision, and target format
- **Actions taken**: sources reviewed, outline or `.pptx` build steps
- **Verified state**: slide count, output file path, and layout/data checks performed
- **Issues / needs from you**: `[TBD]` data gaps, missing tools, or overwrite approval

## Examples

**Good**
> User: "Build a 5-slide `.pptx` summary of `q3_metrics.csv` for the exec team."
> Read `q3_metrics.csv` -> verify revenue (+14%) and churn (2.1%) -> draft 5 action-title slides -> generate `q3_exec_deck.pptx` with `python-pptx` -> verify `len(prs.slides) == 5` -> report path and exact verified metrics used.

**Bad**
> Inventing "25% YoY growth" to fill a chart slide, or saving `deck.pptx` without checking slide count or whether `python-pptx` succeeded.

## Quick checklist
- [ ] Audience and decision defined
- [ ] Every slide has one distinct claim + verified evidence
- [ ] Zero invented figures (missing data marked `[TBD]`)
- [ ] Output path confirmed before overwriting
- [ ] Saved `.pptx` slide count and layout verified
