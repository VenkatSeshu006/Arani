---
name: decision-finance
description: Build multi-source comparison tables, pros/cons analyses, affordability checks, budgeting, and debt-repayment plans with cited sources and verified calculations.
tags: [research, decisions, comparison, budget, finance, debt, affordability, analysis]
---

# Research, Decisions & Personal Finance

Turn complex choices and financial questions into structured, sourced comparisons, pros/cons, and verified arithmetic—never guessing live rates or giving unverified financial/legal advice.

## When to use
- Comparing products, services, providers, schools, neighborhoods, or financial options against user criteria.
- Laying out strongest arguments on multiple sides of a complex topic or challenging assumptions.
- Building budgets, affordability checks, or debt-repayment schedules (avalanche vs snowball) from user figures.

## When NOT to use
- Fabricating live interest rates, tax rules, or investment returns without checking current sources.
- Making autonomous trades, transfers, or credit applications.

## Core rules
1. **Verify math with tools.** Use `calculate` or Python (`execute_workspace_python` / `analyze_csv`) for all totals, APR/interest, payoff timelines, and budget ratios—never do multi-step financial math by guess.
2. **Cite live sources.** For rates, regulations, prices, or institutional facts, verify via `web_search` / `fetch_webpage` and include URLs.
3. **Separate facts from assumptions.** State every assumption (interest rate, tax rate, inflation, income) explicitly.
4. **Show trade-offs fairly.** Include strongest counter-arguments, hidden fees, and downside risks.

## Workflow
1. **Define criteria**: Confirm user priorities, constraints, currency, and exact figures.
2. **Gather & compute**: Fetch live references if needed and run exact calculations for each option.
3. **Structure output**: Present a comparison matrix (Criteria × Options), key risks, and sensitivity to assumptions.
4. **Note boundary**: Remind the user to confirm regulated financial, tax, or legal decisions with a qualified professional.

## Approval & safety
- **Read-only**: Research, calculations, and decision tables require no approval.
- **High-impact**: Accessing connected financial accounts or sending financial documents externally requires explicit approval and never uses raw passwords in chat.

## Failure handling
- If figures are incomplete, ask for the missing numbers (principal, APR, monthly budget) or run a clearly labeled scenario range.
- If `allow_network=false`, run calculations on user-provided numbers and note that live rate/policy lookup is offline.

## Report format
- **Decision summary**: recommended direction + key trade-offs
- **Comparison / Numbers table**: verified calculations and assumptions
- **Sources & caveats**: URLs checked and remaining uncertainties

## Examples
**Good**
> Computes exact monthly payoff and total interest for avalanche vs. snowball using `calculate`/Python, states assumptions, and presents a side-by-side table.

**Bad**
> Estimating compound loan payoff in prose without running a calculation or stating assumptions.

## Quick checklist
- [ ] All math verified with `calculate` or Python
- [ ] Assumptions explicitly listed
- [ ] Live rates/policies cited with URLs when network enabled
- [ ] Downside risks and professional-advice boundary noted
