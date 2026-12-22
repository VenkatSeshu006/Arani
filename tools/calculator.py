"""Bounded, local arithmetic over numeric expressions only."""

import ast
from decimal import Decimal, DecimalException, localcontext
import operator
import re
import statistics


class SafeCalculator:
    MAX_EXPRESSION_CHARS = 256
    MAX_AST_NODES = 100
    MAX_ABS_EXPONENT = 100
    MAX_ADJUSTED_EXPONENT = 1000

    _BINARY_OPERATORS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }

    def answer_request(self, prompt: str) -> str | None:
        """Handle standalone calculations, leaving compound requests to the router."""
        match = re.fullmatch(
            r"(?:please\s+)?(?:calculate|compute|evaluate|what is|what's)\s+(.+?)[?.]?",
            prompt.strip(), re.IGNORECASE,
        )
        if not match or len(match[1]) > self.MAX_EXPRESSION_CHARS:
            return None
        expression = match[1].lower()
        for words, symbol in (
            ("multiplied by", "*"), ("times", "*"), ("divided by", "/"),
            ("plus", "+"), ("minus", "-"), ("×", "*"), ("÷", "/"),
        ):
            expression = expression.replace(words, symbol)
        if not re.fullmatch(r"[0-9.()+*/% \t-]+", expression):
            return None
        try:
            return self.calculate(expression)["result"]
        except ValueError:
            return None

    @staticmethod
    def _validate_values(values: list) -> None:
        if not isinstance(values, list) or not 1 <= len(values) <= 10000:
            raise ValueError("Expected a list of 1 to 10000 numbers")
        if any(type(v) not in (int, float) or not -1e100 <= v <= 1e100 for v in values):
            raise ValueError("Expected finite numbers of magnitude at most 1e100")

    def describe_numbers(self, values: list) -> dict:
        """Summarize a bounded numeric sample without evaluating code."""
        self._validate_values(values)
        modes = statistics.multimode(values)
        return {
            "count": len(values), "mean": statistics.mean(values),
            "median": statistics.median(values), "modes": modes if len(modes) < len(values) else [],
            "population_standard_deviation": statistics.pstdev(values),
            "min": min(values), "max": max(values),
        }

    def linear_trend(self, values: list, periods: int = 0) -> dict:
        """Fit y = intercept + slope * t for equally spaced points, starting at t=1."""
        self._validate_values(values)
        if len(values) < 2 or type(periods) is not int or not 0 <= periods <= 100:
            raise ValueError("Expected at least two observations and 0 to 100 forecast periods")
        n = len(values)
        slope, intercept = statistics.linear_regression(range(1, n + 1), values)
        deviations = [abs(y - (intercept + slope * i)) for i, y in enumerate(values, 1)]
        peak = deviations.index(max(deviations))
        return {
            "slope": slope, "intercept": intercept,
            "largest_absolute_residual": deviations[peak],
            "largest_residual_period": peak + 1,
            "observed_value": values[peak],
            "forecast": [intercept + slope * i for i in range(n + 1, n + periods + 1)],
        }

    def calculate(self, expression: str) -> dict:
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("expression must be a non-empty string")
        expression = expression.strip()
        if len(expression) > self.MAX_EXPRESSION_CHARS:
            raise ValueError("expression exceeds the character limit")

        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as exc:
            raise ValueError("expression is not valid arithmetic") from exc
        if sum(1 for _ in ast.walk(tree)) > self.MAX_AST_NODES:
            raise ValueError("expression exceeds the operation limit")

        def evaluate(node):
            if isinstance(node, ast.Expression):
                return evaluate(node.body)
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                if isinstance(node.value, int):
                    value = Decimal(node.value)
                else:
                    literal = ast.get_source_segment(expression, node).replace("_", "")
                    value = Decimal(literal)
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                value = evaluate(node.operand)
                value = value if isinstance(node.op, ast.UAdd) else -value
            elif isinstance(node, ast.BinOp) and type(node.op) in self._BINARY_OPERATORS:
                left = evaluate(node.left)
                right = evaluate(node.right)
                if isinstance(node.op, ast.Pow):
                    if right != right.to_integral_value() or abs(right) > self.MAX_ABS_EXPONENT:
                        raise ValueError("exponent must be an integer between -100 and 100")
                    value = left ** int(right)
                elif type(node.op) in self._BINARY_OPERATORS:
                    value = self._BINARY_OPERATORS[type(node.op)](left, right)
            else:
                raise ValueError("only numeric literals and basic arithmetic are allowed")

            if not value.is_finite():
                raise ValueError("result must be finite")
            if value and abs(value.adjusted()) > self.MAX_ADJUSTED_EXPONENT:
                raise ValueError("result exceeds the magnitude limit")
            return value

        try:
            with localcontext() as context:
                context.prec = 50
                context.Emax = self.MAX_ADJUSTED_EXPONENT
                context.Emin = -self.MAX_ADJUSTED_EXPONENT
                result = evaluate(tree)
                formatted = str(result.normalize())
        except DecimalException as exc:
            raise ValueError("arithmetic operation is undefined or exceeds the numeric limit") from exc

        return {"expression": expression, "result": formatted}
