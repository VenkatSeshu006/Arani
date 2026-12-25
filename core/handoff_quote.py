"""Verbatim user-word quoting for subagent briefs and model handoffs."""

from __future__ import annotations

DEFAULT_CAP = 1500


def exact_words(text: str | None, max_chars: int = DEFAULT_CAP) -> str:
    t = str(text or "").strip()
    if not t:
        return ""
    if len(t) <= max_chars:
        return f"“{t}”"
    return f"“{t[:max_chars]}… [{len(t) - max_chars} more characters not shown]”"


def user_words_block(user_name: str, words: str | None) -> str:
    q = exact_words(words)
    if not q:
        return ""
    return (
        f"{user_name}'s exact words, quoted verbatim. The brief below is an "
        f"assistant reading of them; if the two ever differ, their words win:\n{q}"
    )


def with_words(message: str, user_name: str, words: str | None) -> str:
    w = str(words or "").strip()
    if not w or w in message:
        return message
    return f"{message}\n\n{user_name}'s exact words: {exact_words(w)}"


def handoff_note(
    *,
    user_name: str,
    assistant: str = "Arani",
    reason: str = "job",
    from_model: str = "",
    kind: str = "",
    words: str = "",
    until_text: str = "",
    because: str = "",
) -> str:
    q = exact_words(words)
    theirs = f"{user_name}'s exact words, quoted verbatim: {q}. " if q else ""
    rule = "Do exactly what they asked without rewording or adding extra tasks."
    if reason == "back":
        return f"(Heads up: {from_model} is available again, so you are back on it.)"
    if reason == "unavailable":
        why = f" ({because})" if because else ""
        retry = f"; retrying around {until_text}" if until_text else ""
        return f"(Handoff: {from_model} is unavailable{why}{retry}, so you are covering as {assistant}. {theirs}{rule})"
    if reason == "limit":
        reset = f" and resets around {until_text}" if until_text else ""
        return f"(Handoff: {from_model} hit its usage limit{reset}, so you are covering as {assistant}. {theirs}{rule})"
    if reason == "named":
        return f"(Handoff: {user_name} asked for you by name while chatting with {from_model}. {theirs}{rule})"
    return f"(Handoff: {from_model} passed this {kind} job to you. {theirs}{rule})"
