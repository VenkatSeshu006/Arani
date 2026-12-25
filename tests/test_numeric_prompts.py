from core.numeric_prompts import numeric_messages
from tests.acceptance.local_soak import probe


def test_fixed_examples_exclude_all_scored_inputs():
    prompts = {probe(i)[1] for i in range(1200)}
    contexts = {}
    for i in range(1200):
        kind, prompt, _ = probe(i)
        context = numeric_messages(prompt)
        if kind not in {"code", "extraction"}:
            assert context is None
            continue
        system, messages = context
        assert messages[-1] == {"role": "user", "content": prompt}
        assert not prompts.intersection(m["content"] for m in messages[:-1])
        assert contexts.setdefault(kind, (system, messages[:-1])) == (system, messages[:-1])


def test_unrelated_questions_keep_their_context():
    assert numeric_messages("What does Python print(12 % 7) output?") is None
    assert numeric_messages("Return the last ID in this list: 1, 2, 3, 4.") is None
