from core.errors import details_text, explain
from core.handoff_quote import exact_words, handoff_note, user_words_block, with_words
from core.model_limits import ModelLimits, first_free, limit_from, until_words


def test_model_limits_and_fallback():
    res = limit_from("HTTP 429 rate limit exceeded; try again in 10 minutes", now=1000.0)
    assert res is not None and res["kind"] == "limit"
    assert res["until"] == 1600.0
    assert until_words(1600.0, now=1000.0)

    limits = ModelLimits(now_fn=lambda: 1000.0)
    limits.mark("openai", 2000.0, kind="limit")
    order = [
        {"provider": "openai", "spec": "openai:gpt"},
        {"provider": "local", "spec": "local:qwen"},
    ]
    pick, skipped = first_free(order, limits)
    assert pick == order[1]
    assert skipped == [order[0]]


def test_handoff_quotes():
    assert exact_words("make it bigger") == "“make it bigger”"
    block = user_words_block("Alex", "keep it short")
    assert "“keep it short”" in block
    assert "keep it short" in with_words("Summarize.", "Alex", "keep it short")
    note = handoff_note(user_name="Alex", reason="limit", from_model="ModelA", words="fix bug", until_text="3:00 pm")
    assert "ModelA" in note and "“fix bug”" in note


def test_error_explainer_and_details():
    p = explain("reply", "HTTP 429 too many requests for sk-proj-1234567890abcdefghijklmnop")
    assert p["code"] == "E24"
    assert len(p["text"]) <= 60
    details = details_text(p, home="C:\\Users\\Alice", user="Alice")
    assert "sk-proj-" not in details
    assert "<key>" in details
