import pytest

from tools.calculator import SafeCalculator


def test_statistics_tool_accepts_only_bounded_numeric_lists(tmp_path):
    from tools.arani_tools import build_registry

    registry = build_registry(workspace_root=str(tmp_path))
    result = registry.execute("describe_numbers", {"values": [1, 2, 2, 3]})
    assert result["mean"] == result["median"] == 2
    assert result["modes"] == [2]
    assert result["population_standard_deviation"] == pytest.approx(0.5 ** 0.5)
    for invalid in ([], [True], [float("nan")], [float("inf")], ["1+1"], [0] * 10001):
        with pytest.raises(ValueError):
            SafeCalculator().describe_numbers(invalid)


def test_linear_trend_uses_time_order_and_bounds_forecasts():
    calc = SafeCalculator()
    result = calc.linear_trend([8, 6, 4, 2], 2)
    assert result["slope"] == -2
    assert result["forecast"] == [0, -2]
    assert calc.linear_trend([0, 1, 20, 3, 4])["largest_residual_period"] == 3
    for values, periods in (([1], 2), ([1, 2], -1), ([1, 2], 101), ([1, 2], True)):
        with pytest.raises(ValueError):
            calc.linear_trend(values, periods)


def test_calculator_observes_precedence_and_exact_decimal_literals():
    calculator = SafeCalculator()

    assert calculator.calculate("2 + 3 * (4 - 1)")["result"] == "11"
    assert calculator.calculate("0.1 + 0.2")["result"] == "0.3"
    assert calculator.calculate("1e-400 + 1e-400")["result"] == "2E-400"


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('whoami')",
        "secret + 1",
        "True + 1",
        "2 ** 101",
        "1 / 0",
    ],
)
def test_calculator_rejects_code_and_undefined_or_excessive_arithmetic(expression):
    with pytest.raises(ValueError):
        SafeCalculator().calculate(expression)


def test_calculator_bounds_expression_size_and_operation_count(monkeypatch):
    calculator = SafeCalculator()
    with pytest.raises(ValueError, match="character limit"):
        calculator.calculate("1" * (calculator.MAX_EXPRESSION_CHARS + 1))

    monkeypatch.setattr(SafeCalculator, "MAX_AST_NODES", 5)
    with pytest.raises(ValueError, match="operation limit"):
        calculator.calculate("1+2+3+4")


def test_calculator_is_registered_and_runs_in_the_normal_data_agent_loop(tmp_path, monkeypatch):
    import core.agent as agent_module
    from agents.orchestrator_agent import OrchestratorAgent
    from core.planner import PlanStep, TaskPlan
    from tools.arani_tools import build_registry
    from tools.project_discovery import ProjectDiscovery

    registry = build_registry(
        workspace_root=str(tmp_path),
        config={"memory": {"enabled": False}, "execution": {"python_enabled": False}},
    )
    assert "calculate" in {item["name"] for item in registry.list_tools()}

    class LoopLLM:
        def __init__(self):
            self.calls = 0

        def generate(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return '{"action":"calculate","arguments":{"expression":"1000 / 4"}}'
            assert "'result': '2.5E+2'" in kwargs["prompt"]
            return '{"action":"finish","answer":"1000 divided by 4 is 250."}'

    model = LoopLLM()
    config = {
        "workspace": {"root": str(tmp_path)},
        "memory": {"enabled": False},
        "execution": {"pytest_enabled": True, "python_enabled": True, "timeout_seconds": 30},
        "agent": {"max_steps": 4},
        "reliability": {"minimum_successful_actions": 1, "loop_repeat_limit": 3, "block_on_unresolved_failures": True},
        "security": {"allow_network": False, "web_research_enabled": False},
    }
    monkeypatch.setattr(agent_module, "AraniLLM", lambda: model)
    monkeypatch.setattr(agent_module.AraniAgent, "_load_config", staticmethod(lambda: config))
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(ProjectDiscovery, "resolve", lambda self, task: None)

    plan = TaskPlan(
        task_title="Calculate a quotient",
        goal="Divide 1000 by 4",
        steps=[PlanStep(
            step_number=1,
            description="Calculate 1000 divided by 4",
            action="analyze_data",
        )],
        risks=[],
    )

    class FakePlanner:
        def create_plan(self, task):
            return plan

    result = OrchestratorAgent(planner=FakePlanner()).run(
        "Calculate 1000 divided by 4"
    )

    assert model.calls == 2
    assert result["status"] == "completed"
    assert result["execution"][0]["agent_name"] == "DataAgent"
    assert result["execution"][0]["output"]["verified"] is True
