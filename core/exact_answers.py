"""Standalone questions with a unique, locally computable answer."""
from graphlib import TopologicalSorter
import operator
import re
from statistics import mean

from tools.calculator import SafeCalculator


def exact_answer(text: str) -> tuple[str, str | None]:
    if len(text) > 2048:
        return "calculator", SafeCalculator().answer_request(text)
    literal = re.fullmatch(
        r"(?:(?:reply|respond|answer)(?: with)? exactly|copy(?: exactly)?)[: ]+([a-zA-Z0-9_.-]{1,128})",
        text, re.I,
    )
    if literal and not (text.lower().startswith("copy") and "." in literal[1]):
        return "literal", literal[1]

    selection = re.fullmatch(
        r"(?:return|give|show)(?: me)? (?:the )?(first|last) (?:id|item|value)"
        r"(?: (?:in|from|of) (?:this|the) list)?:\s*([\w-]+(?:\s*,\s*[\w-]+)+)[.?]?",
        text, re.I,
    )
    if selection:
        items = selection[2].split(",")
        return "list", items[0 if selection[1].lower() == "first" else -1].strip()

    numbers = re.fullmatch(
        r"(?:what is the |calculate (?:the )?)?(?:mean|average) of "
        r"([+-]?\d{1,15}(?:\s*,\s*[+-]?\d{1,15})+)\??", text, re.I,
    )
    if numbers:
        return "calculator", str(mean(map(int, numbers[1].split(","))))

    # Python's signed modulo differs from Decimal. Parse only two integer literals.
    expression = re.fullmatch(
        r"(?:(?i:what does python) )?print\(\s*(-?(?:0|[1-9]\d{0,63}))\s*"
        r"(%|//|\+|-|\*)\s*(-?(?:0|[1-9]\d{0,63}))\s*\) (?i:output)\?",
        text, re.ASCII,
    )
    if expression:
        a, b = int(expression[1]), int(expression[3])
        if b or expression[2] not in ("%", "//"):
            operation = {"%": operator.mod, "//": operator.floordiv, "+": operator.add,
                         "-": operator.sub, "*": operator.mul}
            return "calculator", str(operation[expression[2]](a, b))

    plan = re.fullmatch(
        r"tasks:?\s+([\w-]+(?:,\s*[\w-]+)+)\.\s+(.+)\.\s+which (?:task )?runs first\?",
        text, re.I,
    )
    if plan:
        tasks = {name.strip(): set() for name in plan[1].split(",")}
        for clause in re.split(r"\.\s+", plan[2]):
            edge = re.fullmatch(r"([\w-]+) (?:needs|depends on|requires) ([\w-]+)", clause, re.I)
            if not edge or edge[1] not in tasks or edge[2] not in tasks:
                return "dependencies", None
            tasks[edge[1]].add(edge[2])
        graph = TopologicalSorter(tasks)
        try:
            graph.prepare()
        except ValueError:
            return "dependencies", None
        ready = graph.get_ready()
        return "dependencies", ready[0] if len(ready) == 1 else None

    return "calculator", SafeCalculator().answer_request(text)
