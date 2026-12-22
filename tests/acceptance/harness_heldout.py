"""Opt-in local paired validation on held-out variations of two observed errors."""
from pathlib import Path
from types import SimpleNamespace
import tempfile

from core.llm import AraniLLM
from core.harness_learning import ExperienceLibrary
from core.verified_tasks import VerifiedTask
from tools.benchmark_comparison import run_paired_benchmark


def main():
    import sys
    focused = "--focused" in sys.argv
    repeat = "--repeat" in sys.argv
    unseen = "--unseen" in sys.argv
    transfer = "--transfer" in sys.argv
    if transfer and (repeat or unseen or not focused):
        raise ValueError("Use --transfer with --focused only")
    client = AraniLLM(force_local=True)
    if not client.is_local_endpoint():
        raise RuntimeError("Local endpoint required")
    cases = []
    answers = {}
    for i, (word, start, end) in enumerate([("planet",1,4), ("winter",2,4), ("garden",0,3),
                                            ("basket",1,3), ("silver",2,5), ("pebble",0,4)]):
        if focused:
            word = ["beacon", "bridge", "market", "castle", "velvet", "ribbon"][i]
        if unseen:
            word = ["cobalt", "dynamo", "falcon", "quartz", "violet", "timber"][i]
            start, end = 5-end, 5-start
        task = f"What is printed by Python print('{word}'[{start}:{end}])? Reply only with the letters."
        answers[task] = word[start:end]
        cases.append({"id": f"slice-{focused}-{i}", "task":task})
    for i, code in enumerate(["T19","M63","K84","P58","J27","B45"]):
        if focused:
            code = ["A31","C26","V92","N47","X17","U85"][i]
        if unseen:
            code = ["L42", "R71", "F83", "D91", "W36", "Z25"][i]
        task = ("Read these records. " + "Row: archived. " * (125 + 10*i)
                + f"Final code: {code}. Return only the final code.")
        answers[task] = code
        cases.append({"id": f"extract-{focused}-{i}", "task":task})
    if transfer:
        cases.clear()
        answers.clear()
        for i, (domain, value) in enumerate([
            ("rail departure platform", "7B"), ("shipping depot", "East"),
            ("warehouse aisle", "H4"), ("orchard variety", "Fuji"),
            ("museum exhibit room", "Blue"), ("flight gate", "A14"),
        ]):
            task = (f"Identify the final {domain}. " + "Superseded: West. " * (50 + 10*i)
                    + f"Correction: {value}. Reply with the current value only.")
            answers[task] = value
            cases.append({"id": f"transfer-{i}", "task": task})
    with tempfile.TemporaryDirectory() as folder:
        lib = ExperienceLibrary(Path(folder))
        lib.record_experience("coding", "slice-boundary", cue="Python substring slices",
                              lesson="Index from zero. Include start and exclude stop. Return exactly stop minus start characters.",
                              evidence="The end character was incorrectly included in a prior slice.")
        lib.record_experience("coding", "records", cue="extract final code from repeated records",
                              lesson="Ignore duplicate records and copy only the identifier after the final code label at the end.",
                              evidence="A prior extraction returned a clarification instead of a value.")
        if focused:
            lib.record_experience("coding", "slice-boundary", cue="Python print letters",
                                  lesson="Python slices use zero-based indices and exclude the stop. For example 'abcdef'[1:4] prints bcd, 'abcdef'[2:4] prints cd. Return the substring alone.",
                                  evidence="Prior attempts included the end character.")
        guidance = lib.retrieve_guidance(domain="coding", query="Python slices and extract final code", limit=2)
        assert "duplicate records" in guidance
        # Reopen the library so the measured retrieval crosses a session boundary.
        lib = ExperienceLibrary(Path(folder))
        selected = {task: lib.retrieve_guidance(domain=None if transfer else "coding", query=task, limit=1) for task in answers}

    def run(task, overlay):
        if focused and overlay:
            overlay = selected[task]
        answer = VerifiedTask(SimpleNamespace(llm=client), {}, overlay).generate(
            "You are Arani, a local AI coding agent.", task, max_tokens=32)
        ok = answer.strip().rstrip(".!") == answers[task]
        return {"status":"passed" if ok else "failed", "score":int(ok)}

    if repeat:
        failures = [case for case in cases if not run(case["task"], "")["score"]]
        if not failures:
            print("No repeatable baseline failures.")
            return
        cases = failures
    if unseen:
        cases = [dict(case, id="unseen-" + case["id"]) for case in cases]
    from time import time_ns
    report = run_paired_benchmark(cases, run, guidance=guidance, baseline_id="unguided",
                                  candidate_id="focused" if focused else "reviewed-lessons",
                                  output=f"results/reliability/harness-{'focused' if focused else 'hard'}{'-repeat' if repeat else ''}{'-unseen' if unseen else ''}{'-transfer' if transfer else ''}-{time_ns()}.json")
    print({k:v for k,v in report.items() if k!="results"})


if __name__ == "__main__":
    main()
