"""Paired, deterministic Harness guidance benchmark over held-out cases."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Callable


def run_paired_benchmark(
    cases: list[dict[str, str]],
    run_case: Callable[[str, str], dict[str, Any]],
    *,
    guidance: str,
    baseline_id: str,
    candidate_id: str,
    output: str | Path,
) -> dict[str, Any]:
    """Run each case paired, alternate arm order, persist aggregate-only inputs."""
    if not cases:
        raise ValueError("At least one held-out case is required")
    if not guidance.strip() or not baseline_id.strip() or not candidate_id.strip():
        raise ValueError("guidance and run identifiers must be nonempty")
    clean_cases = []
    for case in cases:
        if not isinstance(case, dict) or not all(isinstance(case.get(k), str) and case[k].strip() for k in ("id", "task")):
            raise ValueError("Each case needs a stable id and task string")
        clean_cases.append({"id": case["id"].strip(), "task": case["task"].strip()})
    ids = [case["id"] for case in clean_cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Case IDs must be unique")

    results: list[dict[str, Any]] = []
    for index, case in enumerate(clean_cases):
        pair: dict[str, Any] = {"case_id": case["id"]}
        arms = (
            ("baseline", baseline_id, ""),
            ("candidate", candidate_id, guidance),
        )
        for arm, run_id, overlay in (arms[::-1] if index % 2 else arms):
            raw = run_case(case["task"], overlay)
            status = str(raw.get("status", "failed")) if isinstance(raw, dict) else "failed"
            score = raw.get("score") if isinstance(raw, dict) else None
            if not isinstance(score, (int, float)) or isinstance(score, bool) or not 0 <= score <= 1:
                if score is not None:
                    raise ValueError("Explicit scores must be finite numbers between zero and one")
                score = 1.0 if status in {"completed", "success", "passed"} else 0.0
            pair[arm] = {"run_id": run_id, "status": status, "score": round(float(score), 4)}
        pair["delta"] = round(pair["candidate"]["score"] - pair["baseline"]["score"], 4)
        results.append(pair)

    deltas = [row["delta"] for row in results]
    wins = sum(delta > 0 for delta in deltas)
    ties = sum(delta == 0 for delta in deltas)
    task_fingerprint = hashlib.sha256("\n".join(case["id"] for case in clean_cases).encode()).hexdigest()
    report = {
        "schema_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "case_count": len(results),
        "case_ids_sha256": task_fingerprint,
        "baseline_id": baseline_id,
        "candidate_id": candidate_id,
        "candidate_guidance_sha256": hashlib.sha256(guidance.encode()).hexdigest(),
        "paired_mean_delta": round(sum(deltas) / len(deltas), 4),
        "candidate_wins": wins,
        "ties": ties,
        "candidate_losses": len(deltas) - wins - ties,
        "results": results,
        "limitation": "Offline harness benchmark; not evidence of improved model weights or unseen-task performance.",
    }
    destination = Path(output).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(json.dumps(report, indent=2), encoding="utf-8")
    temporary.replace(destination)
    return report
