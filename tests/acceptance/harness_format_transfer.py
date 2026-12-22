"""Paired local format test. Learn from a real failed draft, never seed an answer."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from time import time_ns

from core.harness_learning import ExperienceLibrary, ExperienceReflector
from core.llm import AraniLLM
from core.verified_tasks import VerifiedTask
from tools.benchmark_comparison import run_paired_benchmark


def main():
    client = AraniLLM(force_local=True)
    if not client.is_local_endpoint():
        raise RuntimeError("Local inference required")
    runtime = SimpleNamespace(llm=client)
    topics = ["pottery safety", "orchard pruning", "bakery stock rotation",
              "beekeeping basics", "fire drill coordination", "budget review",
              "ice rink maintenance", "exhibition planning", "ferry schedules"]
    requests = [f"Draft a three-slide presentation about {topic}. Include a cover and two practical examples. Return 3 lines including the cover. Use exactly two | separators per content line. Cover format: presentation name | main recommendation. Content format: action | why it matters | concrete example." for topic in topics]

    def evaluate(task, guidance):
        answer = VerifiedTask(runtime, {}, guidance).generate(
            "Return only the requested presentation outline.", task, max_tokens=240)
        rows = VerifiedTask.slide_rows(answer.splitlines())
        valid = (len(rows) == 3 and len({row[0].casefold() for row in rows if row}) == 3
                 and all(2 <= len(row) <= 5 and all(row) for row in rows[1:]))
        return {"status": "passed" if valid else "failed", "score": int(valid)}

    with TemporaryDirectory() as tmp:
        reflector = ExperienceReflector(ExperienceLibrary(tmp))
        for task in requests[:3]:
            if not evaluate(task, "")["score"]:
                reflector.reflect_and_record(task, {"agent": "PiAgentRuntime", "status": "incomplete",
                    "tool_calls": [{"tool": "slide_plan", "status": "failed"}]})
                break
        else:
            print("No observed formatting failure. No learning claim.")
            return
        store = ExperienceLibrary(Path(tmp))
        cases = [{"id": topics[i + 3], "task": task} for i, task in enumerate(requests[3:])]
        guidance = store.retrieve_guidance(domain="writing", query=requests[3], limit=1)
        if not guidance or len(guidance) > 220:
            raise RuntimeError("Learned lesson missing or exceeds runtime budget")
        def run(task, overlay):
            hint = store.retrieve_guidance(domain="writing", query=task, limit=1) if overlay else ""
            assert hint == overlay
            return evaluate(task, hint)
        path = f"results/reliability/format-transfer-{time_ns()}.json"
        report = run_paired_benchmark(cases, run, guidance=guidance, baseline_id="unguided",
                                      candidate_id="observed-repair", output=path)
        print(path, {k: v for k, v in report.items() if k != "results"})


if __name__ == "__main__":
    main()
