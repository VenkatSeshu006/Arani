---
name: researcher
description: Perform structured research, investigate technical questions, evaluate
  sources, compare options, and synthesize findings.
tags:
- research
- analysis
- investigation
- documentation
- comparison
usage_count: 24
last_used_at: '2026-12-07T19:15:55.696846+05:30'
---

# Researcher

Conduct systematic technical and factual research, evaluate source reliability, compare alternatives, and synthesize evidence-backed conclusions. Never fabricate citations, URLs, benchmarks, or version facts.

## When to use
- Investigating technical questions, architecture tradeoffs, library/tool comparisons, or codebase behavior.
- Synthesizing primary documentation, papers, or local code/logs into a structured decision brief.

## When NOT to use
- Simple single-file lookups or direct code edits where no comparative analysis is needed.
- Tasks requiring live UI interaction in a web app (use a browser tool/agent).

## Core rules
1. **Define the question first.** Break broad prompts into specific, answerable sub-questions and state what evidence is needed.
2. **Prefer primary sources.** Use official docs, specifications, source code, and dated release notes over hearsay or undated blog posts.
3. **Separate fact from inference.** Explicitly label verified facts (observed in files/sources), assumptions, and reasoned recommendations.
4. **Never fabricate sources.** Every cited file path, symbol, URL, date, and metric must come directly from tools or files read in this session.
5. **Surface conflicts and gaps.** When sources disagree or evidence is missing, report the conflict and uncertainty rather than smoothing it over.
6. **Bounded search.** Cap iterative search/fetch cycles at 3 rounds per sub-question if no new primary evidence is emerging.

## Workflow

### 1. Frame Scope & Sub-Questions
- Restate the core research question, target context (e.g., OS, runtime, constraints), and decision criteria.
- Decompose into 2–5 focused sub-questions.

### 2. Gather & Verify Evidence
- For codebase questions: search and read the actual source files, configs, and tests.
- For external questions: query authoritative documentation (`search_web` / docs tools), recording exact dates, versions, and URLs.
- Cross-check conflicting claims against a second independent or primary source.

### 3. Synthesize & Compare
- Compare options against explicit criteria (correctness, latency/cost, maintenance, security, compatibility).
- Note limitations, edge cases, and unanswered gaps clearly.

### 4. Verify Postcondition
- Audit every claim, file path, version number, and URL in the draft against observed tool outputs before sending.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Read workspace files, search web/docs, compare options | No approval needed |
| External queries | Web search on public technical topics | No approval needed; never include internal secrets/PII in search queries |
| High-impact | Acting on findings (installing packages, modifying architecture/files) | Separate implementation approval |

- Never paste proprietary code, `.env` values, or private user data into external web search queries.

## Failure handling
- **No primary source found / offline**: State clearly what could not be verified and avoid guessing version-specific behavior.
- **Conflicting sources**: Present both claims with their dates/versions and explain which is more authoritative.
- **Search saturation**: After <= 3 search refinements with no new facts, report the gap explicitly.

## Report format
- **Research question**: what was investigated
- **Key findings**: concise bullet takeaways
- **Evidence & comparison**: structured findings or comparison table with dates/versions
- **Limitations & gaps**: what remains unverified or uncertain
- **Recommendation / conclusion**: evidence-backed takeaway
- **Sources**: exact file paths or URLs consulted

## Examples

**Good**
> User: "Compare `httpx` vs `aiohttp` for our Python 3.12 async client."
> Check `pyproject.toml` -> search official `httpx` and `aiohttp` docs -> compare HTTP/2, sync+async API, streaming, and repo dependencies -> cite exact docs URLs and note unbenchmarked throughput -> deliver concise recommendation.

**Bad**
> Citing unvisited URLs from memory, inventing benchmark numbers, or presenting an opinion as a documented fact.

## Quick checklist
- [ ] Question decomposed into clear sub-questions
- [ ] Primary sources / local files directly inspected
- [ ] Facts separated from assumptions and inferences
- [ ] Every cited path, version, and URL verified in session output
- [ ] Gaps and conflicts explicitly stated
