
"""
Arani Task Planner
Converts a user request into a structured execution plan.
"""

import json
import re
from pydantic import BaseModel, Field, ValidationError
from core.llm import AraniLLM
from core.workflow_evidence import user_authorized_microphone_capture


class PlanStep(BaseModel):
    step_number: int
    description: str
    action: str
    depends_on: list[int] = Field(default_factory=list)
    expected_outputs: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)


class TaskPlan(BaseModel):
    task_title: str
    goal: str
    steps: list[PlanStep] = Field(min_length=1, max_length=20)
    risks: list[str] = Field(default_factory=list)

    def validate_execution_graph(self) -> "TaskPlan":
        """Validate action names, step order, and acyclic backward dependencies."""
        from core.task_critic import TaskCritic
        critique = TaskCritic().critique_plan(self)
        if not critique["passed"]:
            raise ValueError("Invalid task plan: " + "; ".join(critique["findings"]))
        return self


def ordered_checks(task: str) -> TaskPlan | None:
    """Preserve explicit handoffs that single-action shortcuts would swallow."""
    request = re.sub(r"^(?:please\s+)?first[ ,]+", "", task.strip(), flags=re.I)
    parts = re.split(r",?\s+(?:(?:and\s+)?then|afterwards|next,?|finally,?|and subsequently)\s+"
                     r"|,\s+(?:and\s+)?(?=(?:inspect|read|research|calculate|compute|analy[sz]e|verify|validate|cross-check)\s)",
                     request, flags=re.I)
    parallel_inputs = re.split(r"\s+and independently\s+", parts[0], flags=re.I)
    if len(parallel_inputs) > 1:
        if not all(re.match(r"^(?:inspect|read|research)\s+", item, re.I) for item in parallel_inputs):
            return None
        parts = parallel_inputs + parts[1:]
    if not 2 <= len(parts) <= 20 or re.search(
        r"""["'\x60\n;]|\b(?:if|unless|without|except|not|never|instead|delete|send|publish|install|write|edit|create|run)\b""",
        task, re.I
    ):
        return None
    actions = {"inspect": "inspect", "read": "inspect", "research": "research",
               "calculate": "analyze_data", "compute": "analyze_data", "analyze": "analyze_data",
               "analyse": "analyze_data", "summarize": "analyze_data", "compare": "analyze_data",
               "verify": "verify", "validate": "verify", "cross-check": "verify"}
    steps = []
    for i, part in enumerate(parts, 1):
        m = re.match(r"^(?:please )?([\w-]+)\s+\S", part, re.I)
        action = actions.get(m[1].lower()) if m else None
        if not action or (action == "verify" and i == 1):
            return None
        steps.append(PlanStep(step_number=i, action=action, description=part,
                              depends_on=([] if i <= len(parallel_inputs) else
                                          list(range(1, i)) if i == len(parallel_inputs) + 1 else [i - 1]),
                              expected_outputs=[part],
                              acceptance_criteria=[{
                                  "inspect": "Identify the inspected input and relevant observations.",
                                  "research": "Attach source URLs and supporting passages.",
                                  "analyze_data": "Trace conclusions to inputs and calculations.",
                                  "verify": "Check prior results independently and report failures.",
                              }[action]]))
    return TaskPlan(task_title="Ordered checks", goal=task, steps=steps).validate_execution_graph()


def delivery_plan(task: str) -> TaskPlan | None:
    """Recognize data-to-document requests before chat or single-tool shortcuts."""
    text = " ".join(task.lower().split())
    if not re.match(r"^(?:(?:please|can you|could you|i want you to)\s+)*(?:analy[sz]e|read|use|compare|research|find|collect|check|create|make|build|prepare|generate|turn|convert|take)\b", text):
        return None
    if re.search(r"\b(?:don't|do not|without|instead of|no slides|no report)\b", text):
        return None
    slides = re.search(r"\b(?:slides?|deck|presentation|pptx?)\b", text)
    report = re.search(r"\b(?:report|docx)\b", text)
    data = re.search(r"\b(?:excel|xlsx|csv|spreadsheet|workbook)\b", text)
    research = re.search(r"\b(?:research|compare|prices?|pricing)\b", text) and not data
    if not (slides or report) or not (data or research):
        return None
    if not re.search(r"\b(?:create|make|deliver|generate|prepare|produce|build|write|export|turn|convert|save|give|provide)\b", text):
        return None

    steps = []

    def add(action, instruction, expected, dependencies):
        steps.append(PlanStep(step_number=len(steps) + 1, action=action,
                              description=f"{instruction}\nOriginal request: {task}",
                              expected_outputs=[expected], depends_on=dependencies,
                              acceptance_criteria=[instruction]))

    if research:
        add("research", "Collect comparable facts with source URLs, dates and units. Do not write files.",
            "Cited evidence", [])
    add("analyze_data", ("Validate the requested spreadsheet and compute statistics using the file tools."
                         if data else "Compare the supplied research using calculations. Preserve citations and units.")
        + " Return chart categories and numeric series. Stop if inputs are missing. Do not create files.",
        "Verified statistics", [1] if research else [])
    inputs = [step.step_number for step in steps]
    if report:
        add("write", "Create only the report from the analysis and sources using create_docx_document or create_html_report. Read back the saved report.",
            "Report", inputs)
    if slides:
        add("write", "Create only the presentation with create_pptx_presentation. Include a chart from verified "
            "numbers and sources. Inspect saved slides with extract_pptx_text.", "Presentation", [step.step_number for step in steps])
    add("verify", "Check all source evidence, calculations and saved deliverables.", "Verification",
        [step.step_number for step in steps])
    return TaskPlan(task_title="Coordinated delivery" if research or (report and slides) else "Planned delivery",
                    goal=task, steps=steps).validate_execution_graph()


class AraniPlanner:
    _PLAN_CACHE: dict[str, TaskPlan] = {}

    def __init__(self, llm: AraniLLM | None = None):
        self.llm = llm

    def create_plan(self, task: str) -> TaskPlan:
        if plan := ordered_checks(task):
            return plan
        if plan := delivery_plan(task):
            return plan
        # Preserve case and whitespace inside user-provided paths, literals and code.
        cache_key = str(task or "").strip()
        if cache_key and cache_key in self._PLAN_CACHE:
            return self._PLAN_CACHE[cache_key].model_copy(deep=True)
        plan = self._create_plan_uncached(task).validate_execution_graph()
        if cache_key:
            if len(self._PLAN_CACHE) >= 64:
                self._PLAN_CACHE.pop(next(iter(self._PLAN_CACHE)))
            self._PLAN_CACHE[cache_key] = plan.model_copy(deep=True)
        return plan

    def _create_plan_uncached(self, task: str) -> TaskPlan:
        if user_authorized_microphone_capture(task):
            return TaskPlan(
                task_title="Transcribe requested microphone speech",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description="Listen briefly to the default microphone and transcribe locally without saving audio.",
                    action="analyze_data",
                )],
            )

        if re.search(
            r"\b(?:create|generate|synthesize|synthesise)\b.{0,100}\b(?:speech|spoken audio|voice|text.to.speech|tts)\b",
            task,
            re.IGNORECASE | re.DOTALL,
        ):
            return TaskPlan(
                task_title="Generate local speech audio",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description="Create the requested speech WAV in the workspace with the local Windows speech engine.",
                    action="analyze_data",
                    expected_outputs=["A WAV file at the requested workspace path."],
                    acceptance_criteria=[
                        "The WAV file exists and can be reopened.",
                        "The generated speech corresponds to the requested text.",
                    ],
                )],
            )

        if re.match(r"^\s*(?:please\s+)?(?:calculate|compute|evaluate)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Calculate requested values",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description="Use Arani's local calculator or data-analysis tool to evaluate the request.",
                    action="analyze_data",
                )],
            )

        if re.search(
            r"\b(?:create|generate|make|build|prepare|give\s+me|need|want)\b.{0,80}\b(?:presentation|powerpoint|pptx|ppt|slide\s+deck)\b",
            task,
            re.IGNORECASE,
        ) and not re.search(r"\b(?:edit|modify|update)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Create PowerPoint presentation",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=(
                        f"Create the requested PowerPoint presentation ({task.strip()[:400]}) with a content-first outline "
                        "and use create_pptx_presentation for a single-call build when it supports the requested slides. "
                        "Use the stateful document tools only for requested charts or formatting that the consolidated "
                        "builder cannot produce, then extract the saved deck with extract_pptx_text."
                    ),
                    action="write",
                    expected_outputs=["A saved PPTX at the requested workspace path."],
                    acceptance_criteria=[
                        "The presentation contains substantive, topic-specific content for the requested scope.",
                        "The saved PPTX can be reopened and its text verified.",
                    ],
                )],
            )

        if re.search(
            r"\b(?:create|generate|make|build|prepare|give\s+me|need|want)\b.{0,80}\b(?:spreadsheet|workbook|xlsx|excel)\b",
            task,
            re.IGNORECASE,
        ) and not re.search(r"\b(?:edit|modify|update)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Create Excel workbook",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=(
                        f"Create the requested Excel workbook ({task.strip()[:400]}) with the requested sheets and data "
                        "using create_xlsx_workbook for a single-call build when it supports the requested workbook. "
                        "Use the stateful document tools only for formatting not supported by the consolidated builder, "
                        "then read the saved workbook with analyze_xlsx."
                    ),
                    action="write",
                    expected_outputs=["A saved XLSX workbook at the requested workspace path."],
                    acceptance_criteria=[
                        "The workbook contains the requested sheets, data, and formulas with no unrelated filler.",
                        "The saved workbook can be reopened and its contents verified.",
                    ],
                )],
            )

        if re.search(
            r"\b(?:create|generate|make|build|prepare|give\s+me|need|want)\b.{0,80}\b(?:word\s+doc(?:ument)?|docx)\b",
            task,
            re.IGNORECASE,
        ) and not re.search(r"\b(?:edit|modify|update)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Create Word document",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=(
                        f"Create the requested Word document ({task.strip()[:400]}) using "
                        "create_docx_document(relative_path=..., title=..., paragraphs=[...])."
                    ),
                    action="write",
                    expected_outputs=["A saved DOCX at the requested workspace path."],
                    acceptance_criteria=[
                        "The document contains the requested title and content.",
                        "The saved DOCX can be reopened and its text verified.",
                    ],
                )],
            )

        if re.search(
            r"\b(?:analy[sz]e|parse|process)\b.{0,40}\b(?:csv|json|dataset|sales|data)\b",
            task,
            re.IGNORECASE,
        ) and not re.search(r"\b(?:python|script|code|pptx|docx|xlsx)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Analyze workspace data",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=f"Inspect and analyze the requested workspace data using list_files / analyze_csv / analyze_json / calculate: {task.strip()[:300]}",
                    action="analyze_data",
                    expected_outputs=["Calculated summary statistics and findings."],
                    acceptance_criteria=["Computed metrics match the workspace input data."],
                )],
            )

        if re.search(
            r"\b(?:create|write|make)\s+(?:a\s+)?file\s+(?:called|named)\b",
            task,
            re.IGNORECASE,
        ) and not re.search(r"\b(?:python|script|code|pptx|ppt|docx|xlsx|project|app)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Create and verify file",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=f"Create the requested file with safe_write_file and read it back with read_file to confirm: {task.strip()[:300]}",
                    action="write",
                    expected_outputs=["The requested file exists with the exact requested content."],
                    acceptance_criteria=["File is written and read back to confirm its content."],
                )],
            )

        if re.search(
            r"\b(?:read|inspect|open|summari[sz]e|show)\b.{0,40}\b(?:file|files|directory|folder|workspace)\b",
            task,
            re.IGNORECASE,
        ) and not re.search(r"\b(?:edit|modify|update|write|create|delete|fix|refactor)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Inspect workspace files",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=f"Inspect the requested workspace file(s) or directory using read_file / list_files and report observed contents: {task.strip()[:300]}",
                    action="inspect",
                    expected_outputs=["Observed file or directory contents."],
                    acceptance_criteria=["Requested workspace path is read and summarized accurately."],
                )],
            )

        if re.search(
            r"^\s*(?:please\s+)?run\s+(?:the\s+)?(?:pytest|unit\s+tests?|tests?)\b",
            task,
            re.IGNORECASE,
        ) and not re.search(r"\b(?:write|create|fix|edit|modify)\b", task, re.IGNORECASE):
            return TaskPlan(
                task_title="Run workspace tests",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=f"Run the requested test command using run_command and report exact pass/fail counts: {task.strip()[:300]}",
                    action="test",
                    expected_outputs=["Observed test execution summary."],
                    acceptance_criteria=["Test command ran and exact counts were reported."],
                )],
            )

        if (
            re.search(
                r"\b(?:internet|web|online|latest|current|news|stock\s+market|live|today(?:'s)?|last\s+hour)\b",
                task,
                re.IGNORECASE,
            )
            and re.search(
                r"\b(?:find|search|look\s+up|get|fetch|check|research|what(?:'s|\s+is|\s+are)|give\s+me)\b",
                task,
                re.IGNORECASE,
            )
            and not re.search(
                r"\b(?:python|script|file|code|pptx|ppt|presentation|docx|word\s+doc|xlsx|spreadsheet|workbook|screenshot|click|window)\b",
                task,
                re.IGNORECASE,
            )
        ):
            return TaskPlan(
                task_title="Research live web information",
                goal=task.strip(),
                steps=[PlanStep(
                    step_number=1,
                    description=(
                        f"Use web_search, fetch_webpage, or research_topic_ai to gather current online information for: {task.strip()[:300]}"
                    ),
                    action="research",
                )],
            )

        system_prompt = """
You are Arani, a general task planner for a local-first assistant.

Convert the user's request into a clear, practical execution plan that uses
Arani's available capabilities. Requests may involve research, workspace
inspection or editing, testing, verification, or a combination of these; they
are not limited to software engineering.

Rules:
- Break the task into small, sequential steps.
- For every step, provide expected_outputs and measurable acceptance_criteria. For build/create tasks,
  specify the requested software result or artifact and how it can be checked; include tests/build
  steps when the request or acceptance criteria require them.
- Use only these action values: research, analyze_data, inspect, implementation, test, verify,
  write, desktop, vision, web_automation, unsupported. Use unsupported only when a required capability is unavailable;
  explain the missing capability in the step description.
- Use research for gathering information (including web_search, fetch_webpage, and research_topic_ai — never use web_automation for web research); it may be unavailable when web access
  is disabled, so do not imply that current web sources were consulted unless
  the research step actually succeeds.
- Use analyze_data for safe arithmetic, read-only analysis/extraction, local Windows WAV transcription, or explicitly requested local speech WAV creation. Speech generation writes a new workspace file and must not overwrite existing files.
- For requested DOCX/PPTX exact text edits or XLSX cell edits, plan a preview, the matching safe write using its preview fingerprint, and a read-back verification. These edits preserve package parts and reject unsupported or signed documents.
- Use inspect for reading or analyzing available workspace material.
- Use implementation only for changes the user requested. Arani source changes
  still require the separate explicit approval step at execution time.
- Use test only when the user requested tests or the task's acceptance requires
  them. Do not treat planning a test as running it.
- Use verify only to check evidence from preceding work.
- Do not invent tools, integrations, external actions, or capabilities. If a
  necessary part of the request is unavailable, include a step with action
  "unsupported" and explain what capability is missing; Arani will leave it
  unassigned rather than claim completion.
- Do not execute anything.
- Do not write the actual deliverable.
- Identify important risks or assumptions.
- Return ONLY valid JSON.
- Do not use Markdown fences.

Use this exact JSON structure:
{
  "task_title": "short title",
  "goal": "what must be accomplished",
  "steps": [
    {
      "step_number": 1,
      "description": "what needs to be done",
      "action": "research, analyze_data, inspect, implementation, test, verify, write, desktop, vision, web_automation, or unsupported",
      "depends_on": [],
      "expected_outputs": ["specific result or artifact"],
      "acceptance_criteria": ["observable condition proving the result is correct"]
    }
  ],
  "risks": ["potential risk"]
}
"""

        if self.llm is None:
            try:
                self.llm = AraniLLM(role="planner")
            except TypeError:
                self.llm = AraniLLM()

        response = self.llm.generate(
            prompt=task,
            system_prompt=system_prompt,
            temperature=0.1,
            max_tokens=1200,
        )

        try:
            plan_data = self._parse_json(response)
            return TaskPlan.model_validate(plan_data).validate_execution_graph()
        except (json.JSONDecodeError, ValidationError, ValueError, TypeError) as first_error:
            repair_prompt = (
                "Repair this invalid task plan. Return valid JSON only, preserve the user's goal, "
                "use only supported actions, number steps contiguously from 1, limit the plan to 20 steps, "
                "and make each dependency refer only to an earlier step.\n"
                f"Validation error: {str(first_error)[:800]}\n"
                f"Original request: {str(task)[:2000]}\n"
                f"Invalid response: {str(response)[:4000]}"
            )
            repaired = self.llm.generate(
                prompt=repair_prompt,
                system_prompt=system_prompt,
                temperature=0.0,
                max_tokens=1200,
            )
            repaired_data = self._parse_json(repaired)
            return TaskPlan.model_validate(repaired_data).validate_execution_graph()

    @staticmethod
    def _parse_json(response: str) -> dict:
        """Extract JSON from the model response."""

        cleaned = response.strip()

        # Remove Markdown code fences if the model adds them
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()

            if lines and lines[0].startswith("```"):
                lines = lines[1:]

            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]

            cleaned = "\n".join(lines).strip()

        # Parse the JSON response
        return json.loads(cleaned)
