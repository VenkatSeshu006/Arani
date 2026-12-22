---
name: data-analyst
description: Analyze CSV, JSON and Excel datasets and explain statistics.
tags:
- csv
- xlsx
- excel
- spreadsheet
- spreadsheets
- dataset
- datasets
- statistics
- forecast
usage_count: 1
last_used_at: '2026-12-19T01:16:27.841172+05:30'
---
# Data Analyst

Inspect and analyze CSV, JSON, and Excel (`.xlsx`) datasets using real computation tools (Python/`pandas`/`openpyxl`/DuckDB or SQL), grounding every statistic, trend, and conclusion in verified output.

## When to use
- Profiling or summarizing CSV, JSON, TSV, or Excel datasets (row counts, schemas, missing values, distributions).
- Computing aggregations, correlations, cohort breakdowns, or simple forecasts/regressions.
- Cleaning, joining, or exporting derived summary tables to an explicit output file.

## When NOT to use
- Estimating or mentally calculating statistics by eyeballing raw rows—always run code/queries.
- Modifying or overwriting the original source dataset in place without explicit approval.
- Making causal claims from observational correlations without noting limitations.

## Core rules
1. **Inspect schema and data quality first.** Always check exact column names, data types, units, row count, duplicate keys, and missing/null counts before computing metrics.
2. **Compute, never eyeball.** Every count, mean, median, percentile, growth rate, or p-value must come from actual tool/script execution.
3. **Separate observations from assumptions.** State what the data directly shows vs. any filtering, imputation, or modeling assumptions you applied.
4. **Preserve source data.** Treat input files as read-only; write any cleaned outputs or charts to new, explicitly named files.
5. **Handle edge cases explicitly.** Check for mixed date formats, currency strings, `NaN`/zero-division, skewed distributions (report median + IQR alongside mean), and Excel multi-sheet workbooks.
6. **Bounded retries.** Max 3 attempts to fix a failing analysis script; report missing packages or unreadable files clearly.

## Workflow

### 1. Inspect File & Schema
- Verify the file path exists and check its format/size (and sheet names if `.xlsx`).
- Run a quick profiling script (e.g., Python with `pandas`/`csv`/`openpyxl`) to print:
  - Total rows and columns
  - Column names, inferred dtypes, and non-null counts
  - Sample rows (avoiding leaking PII if unnecessary) and duplicate count

### 2. Clean & Compute
- Document any type coercions, null handling, or deduplication applied.
- Run the analysis script to compute the exact requested metrics, groupings, or statistical checks.
- Print intermediate sanity totals (e.g., sum of group counts == total filtered rows).

### 3. Verify Postcondition
- Cross-check totals and edge cases (no silent `NaN` drops, units/currency consistent).
- If an output CSV/XLSX/chart was requested, verify the output file exists and is non-empty.

## Approval & safety
- **Read-only (no approval needed):** Profiling input files, running read-only analysis scripts in memory/scratch.
- **Write (confirm path):** Saving cleaned datasets, summary reports, or charts to the workspace.
- **Destructive (explicit approval every time):** Overwriting or deleting original source datasets.
- Do not install global Python packages silently; check installed libraries first or use the project's virtual environment.

## Failure handling
- **Missing library (e.g., `openpyxl` or `pandas`):** Fall back to Python stdlib (`csv`, `json`, `statistics`) for CSV/JSON, or ask before installing into the active venv.
- **Corrupt / encoding error (`UnicodeDecodeError`):** Retry with `utf-8-sig` or `latin-1` (max 3 attempts) and note the encoding used.
- **Empty or all-null column:** Report it as a data quality finding rather than fabricating values.

## Report format
- **Goal**: analytical question and target dataset(s)
- **Dataset profile**: row count, columns/sheets inspected, missing values, and any filters/assumptions applied
- **Findings**: concrete metrics with exact numbers and supporting evidence
- **Issues / needs from you**: data quality caveats, missing columns, or unverified assumptions

## Examples

**Good**
> User: "Summarize Q4 sales by region from `data/sales.xlsx`."
> Run Python script → inspect sheets (`Orders`, `Returns`) → `Orders` has 4,120 rows, 18 missing `region` values → filter to Q4 (`Oct–Dec`), group by `region`, compute sum, count, and median order value → report exact table, note the 18 excluded null-region rows, and state currency unit (`USD`).

**Bad**
> Reading the first 20 lines of a 5,000-row CSV and guessing "Total revenue is roughly \$50k" without running a calculation.

## Quick checklist
- [ ] Exact file path (and Excel sheet name) verified
- [ ] Row count, column names, types, units, and missing values checked
- [ ] All numbers computed via executed script/query (zero mental math)
- [ ] Observations separated from filtering/modeling assumptions
- [ ] Source dataset left unmodified
- [ ] Retries ≤ 3
