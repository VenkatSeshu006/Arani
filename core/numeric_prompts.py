"""Few-shot prompts for narrow numeric tasks. No evaluation or answer rewriting."""

_MODULO = (
    "You are a Python interpreter. Output only the single digit printed. "
    "For modulo 5 use ONLY the last digit of the dividend. Last digit to remainder: "
    "0->0, 1->1, 2->2, 3->3, 4->4, 5->0, 6->1, 7->2, 8->3, 9->4. No explanation."
)
_THIRD = (
    "Return ONLY the THIRD number. Ignore the first and second numbers. "
    "Copy all digits immediately before the period."
)


def numeric_messages(prompt: str):
    """Add fixed demonstrations only when the instruction matches their scope."""
    import re

    if re.fullmatch(r"What does Python print\((?:0|[1-9][0-9]*) % 5\) output\?", prompt):
        system = _MODULO
        pairs = [
            (f"What does Python print({n} % 5) output?", str(n % 5))
            for n in (71, 304, 129, 623, 42, 1005, 940, 1826, 357, 1538)
        ]
    elif re.fullmatch(r"Return the last ID in this list: [0-9]+, [0-9]+, [0-9]+\.", prompt):
        system = _THIRD
        pairs = [
            (f"Return the last ID in this list: {ids}.", ids.split(", ")[-1])
            for ids in (
                "47, 59, 42", "352, 356, 351", "1856, 1867, 1859", "713, 720, 712",
                "891, 899, 897", "1301, 1309, 1302", "159, 167, 151",
            )
        ]
    else:
        return None
    messages = []
    for question, answer in pairs:
        messages.append({"role": "user", "content": question})
        messages.append({"role": "assistant", "content": answer})
    messages.append({"role": "user", "content": prompt})
    return system, messages
