"""Privacy-preserving Harness2 outcome summary."""

from __future__ import annotations

from typing import Any


def build_harness_report(library, domain: str | None = None) -> dict[str, Any]:
    rows = [row for row in library.outcomes(include_successes=True) if domain is None or row.get("domain") == domain]
    results = []
    for row in rows:
        runs = max(0, int(row.get("runs", 0)))
        failures = max(0, int(row.get("failures", 0)))
        repairs = max(0, min(failures, int(row.get("repairs", 0))))
        unresolved = max(0, failures - repairs)
        results.append({
            "domain": row.get("domain", "general"),
            "tool": row.get("tool", "unknown"),
            "runs": runs,
            "failures": failures,
            "verified_repairs": repairs,
            "unresolved_failures": unresolved,
            "failure_rate": round(failures / runs, 4) if runs else None,
            "repair_rate": round(repairs / failures, 4) if failures else None,
        })
    totals = {
        "runs": sum(row["runs"] for row in results),
        "failures": sum(row["failures"] for row in results),
        "verified_repairs": sum(row["verified_repairs"] for row in results),
        "unresolved_failures": sum(row["unresolved_failures"] for row in results),
    }
    totals["failure_rate"] = round(totals["failures"] / totals["runs"], 4) if totals["runs"] else None
    totals["repair_rate"] = round(totals["verified_repairs"] / totals["failures"], 4) if totals["failures"] else None
    return {"domain": domain, "totals": totals, "tools": results}
