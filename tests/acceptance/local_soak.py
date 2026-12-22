"""Sequential local-only generation probes. Run from an isolated checkout."""
import argparse
import json
from pathlib import Path
import statistics
import time


def probe(i):
    n = i + i // 5 + 7
    return [
        ("copy", f"Copy OK{i:04d}", f"OK{i:04d}"),
        ("code", f"What does Python print({n} % 5) output?", str(n % 5)),
        ("analysis", f"Mean of {n-1}, {n}, {n+1}?", str(n)),
        ("planning", f"Tasks A{i}, B{i}, C{i}. A{i} needs C{i}. C{i} needs B{i}. Which runs first?", f"B{i}"),
        ("extraction", f"Return the last ID in this list: {n}, {n+8}, {n+2}.", str(n+2)),
    ][i % 5]


def run(model, count, output, mixed=False, resume=False):
    suite = "mixed-v2" if mixed else "copy"
    samples = []
    if resume:
        report = json.loads(output.read_text(encoding="utf-8"))
        samples = report["samples"]
        if report.get("suite") != suite or report["model"] != model.model_id or len(samples) > count or any(
            row["kind"] != (probe(i)[0] if mixed else "copy") for i, row in enumerate(samples)
        ):
            raise ValueError("Incompatible benchmark checkpoint")
        if len(samples) == count:
            return report
    output.parent.mkdir(exist_ok=True, parents=True)
    for i in range(len(samples), count):
        start = time.monotonic()
        error = None
        try:
            kind, request, token = probe(i) if mixed else ("copy", f"Reply with exactly OK{i:04d}", f"OK{i:04d}")
            answer = model.generate(prompt=request, system_prompt="Return only the exact answer without explanation or punctuation." if mixed else "Copy the requested token only.",
                                    temperature=0, max_tokens=12)
            match = answer.strip() == token
        except Exception as exc:
            match = False
            error = type(exc).__name__
        samples.append({"kind": kind, "seconds": round(time.monotonic() - start, 3), "exact": match, "error": error})
        durations = sorted(r["seconds"] for r in samples)
        report = {"suite": suite, "model": model.model_id, "requests": len(samples),
                  "active_seconds": round(sum(durations), 3),
                  "p95_s": durations[(95 * len(samples) - 1) // 100],
                  "errors": sum(bool(r["error"]) for r in samples),
                  "exact": sum(r["exact"] for r in samples),
                  "median_s": statistics.median(durations),
                  "samples": samples}
        tmp = output.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(report, indent=2), encoding="utf-8")
        tmp.replace(output)
    return report


if __name__ == "__main__":
    from core.llm import AraniLLM
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--mixed", action="store_true")
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--output", type=Path, default=Path("results/soak.json"))
    args = parser.parse_args()
    if args.count < 1:
        parser.error("count must be positive")
    model = AraniLLM(force_local=True)
    if not model.is_local_endpoint():
        parser.error("Local endpoint required")
    result = run(model, args.count, args.output, args.mixed, args.resume)
    print({k:v for k,v in result.items() if k != "samples"})
    raise SystemExit(int(result["errors"] > 0 or result["exact"] != result["requests"]))
