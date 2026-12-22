"""Bounded local Foundry stability probe with structured, resumable results."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import time
from typing import Any, Callable

DEFAULT_PROMPTS = (
    "Reply with the single word READY.",
    "What is 17 plus 25? Reply with the number only.",
    "Reply with the single word LOCAL.",
)


MIXED_CASES = {
    "What is printed by Python print('dock'[1:3])? Reply only with the two letters.": "oc",
    "Return just the value of id as digits from this JSON: {\"id\":731,\"rank\":4}": "731",
    "Classify 'The backup failed' as OK or ERROR. Return only the label.": "error",
    "Read the following records. " + "Item: inactive. " * 180 + "Final code: R72. Return only the final code.": "r72",
    "Sort 9, 2, 5 in ascending order. Return only the three digits without separators.": "259",
}


class IncorrectAnswer(ValueError):
    """Model responded, but the response did not meet the expected contract."""


def run_soak(
    *,
    requests: int = 30,
    interval_seconds: float = 0.0,
    output: str | Path,
    prompts: tuple[str, ...] = DEFAULT_PROMPTS,
    client_factory: Callable[[], Any] | None = None,
    stop_after_consecutive_failures: int = 3,
    local_routing: bool = False,
    base_url: str | None = None,
    model: str | None = None,
    max_tokens: int = 32,
) -> dict[str, Any]:
    """Run local-only prompts and atomically checkpoint every result."""
    if type(requests) is not int or not 1 <= requests <= 1000:
        raise ValueError("requests must be an integer between 1 and 1000")
    if not 0 <= interval_seconds <= 3600:
        raise ValueError("interval_seconds must be between 0 and 3600")
    if not prompts or any(not isinstance(prompt, str) or not prompt.strip() for prompt in prompts):
        raise ValueError("prompts must contain nonempty deterministic prompt strings")
    if not 1 <= stop_after_consecutive_failures <= 20:
        raise ValueError("stop_after_consecutive_failures must be between 1 and 20")

    if client_factory is None:
        from core.llm import AraniLLM
        if base_url:
            AraniLLM._validate_local_endpoint(base_url)
        client_factory = lambda: AraniLLM(
            force_local=True,
            local_base_url=base_url,
            model_override=model,
        )
    client = client_factory()
    if hasattr(client, "is_local_endpoint") and not client.is_local_endpoint():
        raise PermissionError("Foundry soak refuses non-local model endpoints")

    destination = Path(output).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    started_at = datetime.now(timezone.utc).isoformat()
    results: list[dict[str, Any]] = []
    consecutive_failures = 0
    longest_failure_streak = 0

    def checkpoint(stopped_reason: str | None = None) -> dict[str, Any]:
        successful = [row for row in results if row["status"] == "success"]
        failed = [row for row in results if row["status"] != "success"]
        durations = [float(row["duration_seconds"]) for row in results]
        report = {
            "schema_version": 1,
            "started_at": started_at,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "endpoint_scope": "local Foundry only",
            "requested": requests,
            "local_routing": local_routing,
            "literal_answers": sum(row.get("route") == "literal" for row in results),
            "model": str(getattr(client, "model_id", "unknown")),
            "workload": "mixed" if prompts == DEFAULT_PROMPTS + tuple(MIXED_CASES) else "default" if prompts == DEFAULT_PROMPTS else "custom",
            "per_prompt": [{"id": i, "attempts": sum(r["prompt_id"] == i for r in results),
                            "failures": sum(r["prompt_id"] == i for r in failed)} for i in range(len(prompts))],
            "attempted": len(results),
            "succeeded": len(successful),
            "failed": len(failed),
            "incorrect": sum(row.get("error_type") == "IncorrectAnswer" for row in failed),
            "request_errors": sum(row.get("error_type") != "IncorrectAnswer" for row in failed),
            "consecutive_failure_limit": stop_after_consecutive_failures,
            "longest_failure_streak": longest_failure_streak,
            "stopped_reason": stopped_reason,
            "latency_seconds": {
                "median": statistics.median(durations) if durations else None,
                "p95": _percentile(durations, 0.95) if durations else None,
                "max": max(durations) if durations else None,
            },
            "results": results,
        }
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        temporary.write_text(json.dumps(report, indent=2), encoding="utf-8")
        for delay in (0.05, 0.15, 0.5, 1.0, None):
            try:
                temporary.replace(destination)
                break
            except PermissionError:
                if delay is None:
                    raise
                time.sleep(delay)
        return report

    expected = dict(zip(DEFAULT_PROMPTS, ("ready", "42", "local")))
    expected.update(MIXED_CASES)
    reason = None
    for index in range(requests):
        prompt = prompts[index % len(prompts)]
        start = time.perf_counter()
        try:
            route = "model"
            if local_routing:
                from core.frontdoor import _literal_answer
                answer = _literal_answer(prompt)
                if answer is not None:
                    route = "literal"
            if route == "model" and hasattr(client, "generate"):
                answer = client.generate(prompt, max_tokens=max_tokens)
            elif route == "model":
                answer = client.chat(
                    messages=[{"role": "user", "content": prompt}],
                    max_tokens=max_tokens,
                    temperature=0,
                )
            if not isinstance(answer, str) or not answer.strip():
                raise RuntimeError("Local model returned an empty response")
            if prompt in expected and answer.strip().rstrip(".!").casefold() != expected[prompt]:
                raise IncorrectAnswer("Incorrect response to deterministic local probe")
            row = {"index": index + 1, "prompt_id": index % len(prompts),
                   "status": "success", "duration_seconds": round(time.perf_counter() - start, 4),
                   "response_chars": len(answer)}
            consecutive_failures = 0
        except Exception as exc:
            row = {"index": index + 1, "prompt_id": index % len(prompts),
                   "status": "failed", "duration_seconds": round(time.perf_counter() - start, 4),
                   "error_type": type(exc).__name__, "error": str(exc)[:300]}
            consecutive_failures = 0 if isinstance(exc, IncorrectAnswer) else consecutive_failures + 1
            if consecutive_failures > longest_failure_streak:
                longest_failure_streak = consecutive_failures
        row["route"] = route
        results.append(row)
        if consecutive_failures >= stop_after_consecutive_failures:
            reason = "consecutive failure limit reached"
            break
        checkpoint()
        if index + 1 < requests and interval_seconds:
            time.sleep(interval_seconds)
    return checkpoint(reason)


def _percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * quantile + 0.5)))
    return round(ordered[index], 4)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a bounded local Foundry stability probe")
    parser.add_argument("--local-routing", action="store_true")
    parser.add_argument("--mixed", action="store_true")
    parser.add_argument("--requests", type=int, default=30)
    parser.add_argument("--interval-seconds", type=float, default=0)
    parser.add_argument("--output", type=Path, default=Path("results/foundry-soak.json"))
    parser.add_argument("--stop-after-consecutive-failures", type=int, default=3)
    parser.add_argument("--base-url", type=str, default=None, help="Explicit loopback OpenAI-compatible endpoint (e.g. Ollama/llama.cpp/vLLM)")
    parser.add_argument("--model", type=str, default=None, help="Optional model ID override")
    parser.add_argument("--max-tokens", type=int, default=32, help="Max tokens per probe response")
    args = parser.parse_args()
    report = run_soak(
        requests=args.requests,
        local_routing=args.local_routing,
        prompts=DEFAULT_PROMPTS + tuple(MIXED_CASES) if args.mixed else DEFAULT_PROMPTS,
        interval_seconds=args.interval_seconds,
        output=args.output,
        stop_after_consecutive_failures=args.stop_after_consecutive_failures,
        base_url=args.base_url,
        model=args.model,
        max_tokens=args.max_tokens,
    )
    print(json.dumps({k: v for k, v in report.items() if k != "results"}, indent=2))
    return 0 if report["failed"] == 0 and report["attempted"] == report["requested"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
