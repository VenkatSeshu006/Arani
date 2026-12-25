"""Run the two numeric mixed-v2 categories with fixed few-shot context."""
from collections import Counter

from core.numeric_prompts import numeric_messages
from tests.acceptance.local_soak import probe


def evaluate(model):
    scores = Counter()
    for i in range(1200):
        kind, prompt, expected = probe(i)
        if kind not in {"code", "extraction"}:
            continue
        system, messages = numeric_messages(prompt)
        answer = model.chat(messages=messages, system_prompt=system, temperature=0, max_tokens=12)
        scores[kind] += answer.strip() == expected
    return scores


if __name__ == "__main__":
    from core.llm import AraniLLM

    model = AraniLLM(force_local=True, model_override="qwen2.5-coder-3b-instruct-generic-gpu:2")
    if not model.is_local_endpoint():
        raise SystemExit("Local endpoint required")
    print(model.model_id, "mixed-v2 numeric few-shot")
    scores = evaluate(model)
    for kind, correct in scores.items():
        print(f"{kind} {correct}/240 ({correct / 240:.2%})")
    raise SystemExit(int(any(scores[k] <= 216 for k in ("code", "extraction"))))
