import pytest

import core.planner as planner_module
from core.planner import AraniPlanner


def test_planner_does_not_connect_to_foundry_until_used(monkeypatch):
    created = []

    class FakeLLM:
        def __init__(self):
            created.append(True)

        def generate(self, **kwargs):
            return (
                '{"task_title":"Inspect","goal":"Inspect project",'
                '"steps":[{"step_number":1,"description":"Inspect files",'
                '"action":"inspect"}],"risks":[]}'
            )

    monkeypatch.setattr(planner_module, "AraniLLM", FakeLLM)
    planner = AraniPlanner()

    assert created == []
    plan = planner.create_plan("Inspect project")

    assert created == [True]
    assert plan.task_title == "Inspect"


def test_planner_can_be_initialized_with_an_existing_local_llm():
    class FakeLLM:
        def generate(self, **kwargs):
            return (
                '{"task_title":"Research","goal":"Research topic",'
                '"steps":[{"step_number":1,"description":"Research",'
                '"action":"research"}],"risks":[]}'
            )

    planner = AraniPlanner(FakeLLM())

    assert planner.create_plan("Research topic").task_title == "Research"


def test_planner_prompt_covers_non_coding_work_and_limits_actions_to_capabilities():
    class RecordingLLM:
        system_prompt = None

        def generate(self, **kwargs):
            self.system_prompt = kwargs["system_prompt"]
            return (
                '{"task_title":"Plan a trip","goal":"Gather current information",'
                '"steps":[{"step_number":1,"description":"Research options",'
                '"action":"research"}],"risks":[]}'
            )

    llm = RecordingLLM()
    plan = AraniPlanner(llm).create_plan("Help me plan a trip")

    assert plan.steps[0].action == "research"
    assert "not limited to software engineering" in llm.system_prompt
    assert '"unsupported"' in llm.system_prompt
    assert "Use only these action values: research, analyze_data, inspect, implementation, test, verify," in llm.system_prompt
    assert "unsupported. Use unsupported only when a required capability is unavailable" in llm.system_prompt
    assert "Do not invent tools, integrations, external actions, or capabilities" in llm.system_prompt


def test_planner_routes_calculations_to_local_data_agent_without_model_guessing():
    class UnexpectedLLM:
        def generate(self, **kwargs):
            raise AssertionError("Safe calculation routing should not need model planning")

    plan = AraniPlanner(UnexpectedLLM()).create_plan(
        "Calculate 19 multiplied by 23 and report the exact result."
    )

    assert plan.steps[0].action == "analyze_data"
    assert "local calculator" in plan.steps[0].description


def test_planner_routes_explicit_speech_generation_to_local_data_agent():
    class UnexpectedLLM:
        def generate(self, **kwargs):
            raise AssertionError("Speech generation should use the local media capability")

    plan = AraniPlanner(UnexpectedLLM()).create_plan(
        "Create a WAV speech file in voice.wav from the text Hello Arani."
    )

    assert plan.steps[0].action == "analyze_data"
    assert "local Windows speech engine" in plan.steps[0].description
    assert plan.steps[0].expected_outputs == ["A WAV file at the requested workspace path."]
    assert len(plan.steps[0].acceptance_criteria) == 2


@pytest.mark.parametrize(
    ("task", "expected_extension"),
    [
        ("Build a PowerPoint presentation about Arani", "PPTX"),
        ("Create an Excel workbook for project tracking", "XLSX"),
        ("Make a Word document with project notes", "DOCX"),
    ],
)
def test_document_creation_plans_include_outputs_and_acceptance_criteria(task, expected_extension):
    plan = AraniPlanner().create_plan(task)

    assert len(plan.steps) == 1
    step = plan.steps[0]
    assert step.expected_outputs
    assert expected_extension in step.expected_outputs[0]
    assert len(step.acceptance_criteria) >= 2


def test_presentation_plan_prefers_one_build_call_and_saved_deck_readback():
    plan = AraniPlanner().create_plan("Build a PowerPoint presentation about Arani")

    description = plan.steps[0].description
    assert "create_pptx_presentation" in description
    assert "extract_pptx_text" in description


def test_planner_routes_explicit_microphone_listening_to_local_data_agent():
    class UnexpectedLLM:
        def generate(self, **kwargs):
            raise AssertionError("Explicit microphone capture should use the local speech capability")

    plan = AraniPlanner(UnexpectedLLM()).create_plan(
        "Listen to my microphone and transcribe what I say"
    )

    assert plan.steps[0].action == "analyze_data"
    assert "without saving audio" in plan.steps[0].description
