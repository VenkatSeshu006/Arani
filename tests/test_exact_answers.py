from core.exact_answers import exact_answer
from core.frontdoor import handle_message
from tests.acceptance.local_soak import probe


def test_mixed_v2_frontdoor():
    for i in range(1200):
        kind, question, expected = probe(i)
        response = handle_message(question, "cli", "local")
        assert response["lane"] == 2 and response["answer"] == expected, (kind, question)


def test_other_inputs():
    for question, answer in [
        ("What does Python print(-17 % 6) output?", "1"),
        ("What does Python print(23 // -7) output?", "-4"),
        ("Average of -8, 2, 5, 3", "0.5"),
        ("Show the first item from the list: A-05, X-1", "A-05"),
        ("Return last ID: X, 0007, 003", "003"),
        ("Tasks: cook, shop, serve. serve requires cook. cook needs shop. Which task runs first?", "shop"),
    ]:
        assert exact_answer(question)[1] == answer


def test_ambiguous_or_unsafe_inputs_fall_through():
    for question in [
        "What does Python print(2 % 0) output?",
        "What does Python print(open('secret')) output?",
        "Copy report.pdf",
        "Return last ID: a, b and save it",
        "Mean of 1, 2, 3 and explain",
        "Tasks A, B, C. A needs B. Which runs first?",
        "Tasks A, B, C. A needs B. B needs A. Which runs first?",
        "Tasks A, B. A needs X. Which runs first?",
    ]:
        assert exact_answer(question)[1] is None
