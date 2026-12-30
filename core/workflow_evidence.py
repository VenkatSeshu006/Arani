"""Evidence tracker for Arani developer workflows.

Stages are credited from successful registered-tool executions only. Task
classification uses word-boundary matching to avoid false bug-task detection
(e.g. the word 'prefix' must not trigger the 'fix' keyword).
"""
from __future__ import annotations

import re


WORKSPACE_MUTATION_PATTERN = re.compile(
    r"\b(write|create|build|make|implement|add|change|update|modify|edit|"
    r"delete|remove|refactor|fix|repair|debug|develop|generate|synthesize|synthesise|improve|save)\b",
    re.IGNORECASE,
)
READ_ONLY_REQUEST_PATTERN = re.compile(
    r"^\s*(?:(?:ok|okay|alright|so|hey|hi|well|please)\s*,?\s*)*"
    r"(?:(?:can|could|would)\s+you\s+)?"
    r"(?:research|search|find|summarize|compare|explain|describe|"
    r"tell\s+me|update\s+me|give\s+me\s+a\s+list|what|how|why|do\s+we\s+have)\b",
    re.IGNORECASE,
)
CODE_CHANGE_PATTERN = re.compile(
    r"\b(?:code|coding|program(?:ming)?|script|function|class|module|package|"
    r"software|feature|bug|crash|exception|debug|refactor|api|endpoint|"
    r"application|app|parser|compiler)\b|"
    r"\.(?:py|pyi|js|jsx|ts|tsx|mjs|cjs|java|go|rs|cs|c|h|cpp|cc|hpp|"
    r"php|rb|swift|kt|scala|sh)\b|"
    r"\bfix\b.{0,60}\b(?:error|broken|failure|code|script|function|class|"
    r"module|software|api|endpoint|parser|compiler)\b",
    re.IGNORECASE,
)


def user_requested_workspace_mutation(task: str) -> bool:
    """Require a workspace mutation verb in the user's requested action clause."""
    task = task or ""
    if user_authorized_memory_operations(task):
        clauses = re.split(r"\b(?:and then|then|and|but also)\b", task, flags=re.IGNORECASE)
        first_clause = clauses[0]
        if re.match(
            r"^\s*(?:please\s+)?(?:remember\s+(?:that|my|i|we|this|the fact)|"
            r"(?:save|store|keep)\b.{0,80}\bin\s+(?:my\s+)?memory|"
            r"(?:forget|delete|remove)\b.{0,80}\b(?:memory|memories|saved fact|"
            r"remembered fact|that\s+i\s+|my\s+(?:saved\s+)?(?:preference|fact)|"
            r"(?:session|task|execution|arani)\s+history))",
            first_clause,
            re.IGNORECASE,
        ):
            return any(WORKSPACE_MUTATION_PATTERN.search(clause) for clause in clauses[1:])
    if READ_ONLY_REQUEST_PATTERN.search(task):
        clauses = re.split(r"\b(?:and then|then|and|but also)\b", task, maxsplit=1, flags=re.IGNORECASE)
        if len(clauses) < 2 or READ_ONLY_REQUEST_PATTERN.search(clauses[1]):
            return False
        return bool(WORKSPACE_MUTATION_PATTERN.search(clauses[1]))
    return bool(WORKSPACE_MUTATION_PATTERN.search(task))


def user_requested_code_change(task: str) -> bool:
    """Identify requested workspace changes that need the bounded code-test stage."""
    return bool(
        user_requested_workspace_mutation(task)
        and (CODE_CHANGE_PATTERN.search(task or "") or user_requested_arani_upgrade(task))
    )


def user_requested_arani_upgrade(task: str) -> bool:
    """Require an explicit mutation request naming Arani itself."""
    task = task or ""
    if not user_requested_workspace_mutation(task):
        return False
    return bool(re.search(
        r"\b(?:upgrade|improve|change|modify|edit|refactor|fix|update)\b"
        r".{0,80}\barani\b|\barani(?:'s)?\b.{0,80}\b"
        r"(?:source|code|upgrade|implementation)\b",
        task,
        re.IGNORECASE,
    ))


def user_requested_test_execution(task: str) -> bool:
    task = task or ""
    explicitly_requested = bool(re.search(
        r"\b(?:run|execute|launch)\s+(?:the\s+)?(?:pytest|tests?|test suite)\b|"
        r"\btest\s+(?:the\s+)?(?:project|code|changes|implementation)\b",
        task,
        re.IGNORECASE,
    ))
    # A code change uses Arani's required verification workflow. The test runner
    # remains unavailable for read-only and non-code workspace requests.
    return explicitly_requested or user_requested_code_change(task)


def user_authorized_microphone_capture(task: str) -> bool:
    """Expose live microphone capture only for an explicit listen/record request."""
    return bool(re.search(
        r"\b(?:listen|record|capture|transcribe)\b.{0,80}\b(?:microphone|mic|default audio device)\b|"
        r"\b(?:microphone|mic|default audio device)\b.{0,80}\b(?:listen|record|capture|transcribe)\b",
        task or "",
        re.IGNORECASE | re.DOTALL,
    ))


_QUOTED_LITERAL = re.compile(
    r"""(?<!\w)'[^'\n]*'(?!\w)|"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’|`[^`\n]*`"""
)


def instruction_text(task: str) -> str:
    """Keep quoted arguments opaque while checking intent and permissions."""
    return _QUOTED_LITERAL.sub("…", task or "")


def user_authorized_scheduler_operations(task: str) -> set[str]:
    """Limit scheduler controls to operations explicit in the original request."""
    task = instruction_text(task)
    if READ_ONLY_REQUEST_PATTERN.search(task):
        clauses = re.split(r"\b(?:and then|then|and|but also)\b", task, maxsplit=1, flags=re.IGNORECASE)
        if len(clauses) < 2 or READ_ONLY_REQUEST_PATTERN.search(clauses[1]):
            if re.match(r"^\s*(?:what|which|list|show|view|check)\b", task, re.IGNORECASE) and re.search(
                r"\b(?:scheduled tasks?|reminders?|jobs?)\b", task, re.IGNORECASE
            ):
                return {"list"}
            return set()
        task = clauses[1]

    operations = set()
    if re.search(
        r"\b(?:list|show|view|check)\b.{0,60}\b(?:scheduled tasks?|reminders?|jobs?)\b|"
        r"\bwhat\b.{0,30}\b(?:scheduled tasks?|reminders?|jobs?)\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("list")
    if re.search(
        r"\b(?:schedule|remind me|(?:need|set|create|add)\s+(?:a\s+)?reminder)\b.{0,80}\b(?:task|reminder|job|to|at|tomorrow|daily|every)\b|"
        r"\bcreate\b.{0,40}\b(?:scheduled|recurring) task\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("create")
    for operation in ("pause", "resume", "cancel", "retry"):
        if re.search(
            rf"\b{operation}\b.{{0,80}}\b(?:(?:failed|interrupted)\s+)?(?:scheduled\s+)?(?:tasks?|reminders?|jobs?)\b",
            task,
            re.IGNORECASE,
        ):
            operations.add(operation)
    return operations


def user_authorized_memory_operations(task: str) -> set[str]:
    """Return only memory actions explicitly requested by the user."""
    task = task or ""
    operations: set[str] = set()

    if re.search(
        r"\b(?:remember\s+(?:that|my|i|we|this|the fact)|"
        r"(?:save|store|keep)\b.{0,80}\bin\s+(?:my\s+)?memory)\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("remember")

    if re.search(
        r"\b(?:memory hygiene|audit\s+(?:my\s+)?memories|review\s+(?:my\s+)?memories|"
        r"check\s+(?:my\s+)?memory retention)\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("hygiene")

    if re.search(
        r"\b(?:what\s+(?:do\s+you\s+remember|have\s+you\s+saved)|"
        r"(?:recall|retrieve|search|find|look\s+up|list|show|view)\b.{0,60}"
        r"\b(?:memory|memories|saved facts|remembered facts))\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"recall", "list"})

    if re.search(
        r"\b(?:show|list|view|review)\b.{0,60}\b(?:session|task|execution|arani)\s+history\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("history")

    if re.search(
        r"\b(?:delete|remove|clear|erase)\b.{0,80}\b(?:session|task|execution|arani)\s+history\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("delete_history")

    if re.search(
        r"\b(?:forget|delete|remove)\b.{0,80}\b(?:memory|memories|saved fact|"
        r"remembered fact|that\s+i\s+|my\s+(?:saved\s+)?(?:preference|fact))\b",
        task,
        re.IGNORECASE,
    ):
        # Deletion requires finding and reviewing a matching record first.
        operations.update({"recall", "list", "delete"})

    return operations


def user_authorized_integration_operations(task: str) -> set[str]:
    """Return open-source feature integration operations authorized by the user."""
    task = task or ""
    operations: set[str] = set()
    if re.search(
        r"\b(?:integrate|port|adopt|import)\b.{0,80}\b(?:feature|features|open[- ]?source|repo|repository|library|project)\b|"
        r"\b(?:open[- ]?source|feature)\s+integration\b|\bintegration\s+plan\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"inspect_source", "create_plan", "list_plans", "get_plan"})
    if re.search(
        r"\b(?:list|show|view|check)\b.{0,60}\bintegration\s+plans?\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"list_plans", "get_plan"})
    if re.search(
        r"\b(?:approve|accept|reject|deny)\b.{0,60}\b(?:feature|integration)\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"list_plans", "get_plan", "decide_feature"})
    return operations


def user_authorized_skill_operations(task: str) -> set[str]:
    """Return local skill management operations explicitly authorized by the user."""
    task = task or ""
    operations: set[str] = set()
    if re.search(
        r"\b(?:list|show|view|search|read|inspect)\b.{0,50}\bskills?\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"list", "read"})
    if re.search(
        r"\b(?:create|save|author|build|turn|promote|write|make|learn)\b.{0,60}\bskill\b",
        task,
        re.IGNORECASE,
    ) or re.search(
        r"\blearn\b.{0,40}\bskill\b|\bturn\b.{0,40}\bskill\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"list", "read", "create"})
    if re.search(
        r"\b(?:update|patch|refine|edit|improve|modify)\b.{0,60}\bskill\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"list", "read", "patch"})
    return operations


def user_authorized_workflow_lesson_operations(task: str) -> set[str]:
    """Return lesson operations explicitly requested by the user."""
    task = task or ""
    operations: set[str] = set()
    if re.search(
        r"\b(?:list|show|inspect|review)\b.{0,60}\b(?:workflow\s+)?lessons?\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("list")
    if re.search(
        r"\b(?:promote|approve)\b.{0,60}\b(?:workflow\s+)?lesson\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("promote")
    if re.search(
        r"\b(?:remove|delete)\b.{0,60}\b(?:workflow\s+)?lesson\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("remove")
    if re.search(
        r"\b(?:save|record|add|promote)\b.{0,80}\b(?:as\s+a\s+)?general\s+workflow\s+lesson\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("record_correction")
    return operations


class DeveloperStageTracker:
    BUG_PATTERN = r"\b(bug|fix|error|crash|broken|exception|debug|diagnos|repair)\b"
    TEST_PATTERN = r"\b(test|testing|pytest|coverage|test suite)\b"

    def __init__(self, task: str):
        self.task = task or ""
        self.is_code_change_task = user_requested_code_change(self.task)
        is_new_doc_creation = bool(
            re.search(
                r"\b(?:create|generate|make|build|prepare|give\s+me|need|want)\b.{0,80}\b(?:presentation|powerpoint|pptx|ppt|slide\s+deck|spreadsheet|workbook|xlsx|excel|word\s+doc(?:ument)?|docx)\b",
                self.task,
                re.IGNORECASE,
            )
            and not re.search(
                r"\b(?:edit|modify|update|patch|replace|fix|refactor)\b",
                self.task,
                re.IGNORECASE,
            )
        )
        self.is_artifact_creation = is_new_doc_creation
        self.is_developer_task = self.is_code_change_task or (
            user_requested_workspace_mutation(self.task)
            and bool(re.search(r"\.(?:docx|pptx|xlsx)\b", self.task, re.IGNORECASE))
            and not is_new_doc_creation
        )
        self.is_bug_task = self.is_code_change_task and bool(
            re.search(self.BUG_PATTERN, self.task, re.IGNORECASE)
        )
        self.is_testing_task = bool(re.search(self.TEST_PATTERN, self.task, re.IGNORECASE))
        self.is_greenfield = bool(
            re.search(
                r"\b(?:write|create|make|generate)\b.{0,60}\b(?:function|script|class|program|snippet|module)\b",
                self.task,
                re.IGNORECASE | re.DOTALL,
            )
            and not re.search(
                r"\b(?:feature|existing|our|attached|codebase|repo|project|endpoint|integrat\w*|bug|fix|refactor|modify|update|patch|edit|debug)\b",
                self.task,
                re.IGNORECASE,
            )
        )

        self.required = []
        if self.is_developer_task:
            if self.is_greenfield:
                self.required = ["implement"]
                if self.is_code_change_task or user_requested_test_execution(self.task):
                    self.required.append("test")
            else:
                self.required = ["inspect", "locate", "plan"]
                if self.is_bug_task:
                    self.required.append("diagnose")
                if self.is_code_change_task or user_requested_test_execution(self.task):
                    self.required.append("test_design")
                self.required.extend(["preview", "implement", "validate"])
                if self.is_code_change_task or user_requested_test_execution(self.task):
                    self.required.append("test")
                self.required.append("final_review")
        elif self.is_artifact_creation:
            self.required = ["artifact_write", "artifact_readback"]

        self.completed: list[str] = []
        self._implemented = False
        self._tested = False

    def mutation_block_reasons(self) -> list[str]:
        if not self.is_developer_task or self.is_greenfield:
            return []
        prerequisites = ["inspect", "locate", "plan"]
        if self.is_bug_task:
            prerequisites.append("diagnose")
        if self.is_code_change_task or user_requested_test_execution(self.task):
            prerequisites.append("test_design")
        prerequisites.append("preview")
        return [stage for stage in prerequisites if stage not in self.completed]

    def record_success(self, tool: str) -> list[str]:
        if not self.is_developer_task and not self.is_artifact_creation:
            return []
        before = set(self.completed)

        if self.is_artifact_creation:
            if tool in {
                "create_docx_document",
                "create_pptx_presentation",
                "create_xlsx_workbook",
                "document_save_presentation",
                "document_save_workbook",
            }:
                self._credit("artifact_write")
            if tool in {"extract_docx_text", "extract_pptx_text", "analyze_xlsx"}:
                self._credit("artifact_readback")

        if not self.is_developer_task:
            return [stage for stage in self.completed if stage not in before]

        # Inspection and location evidence can be produced by the actual tools
        # available in Arani; analyze_codebase is optional, not mandatory.
        if tool in {
            "analyze_codebase", "project_health_snapshot", "inspect_file",
            "read_file", "read_file_range", "git_status", "git_diff",
            "analyze_xlsx", "extract_docx_text", "extract_pptx_text",
        }:
            self._credit("inspect")
        if tool in {
            "project_health_snapshot", "list_files", "inspect_file",
            "read_file", "read_file_range", "discover_tests", "search_codebase",
        }:
            self._credit("locate")
        if tool == "create_development_plan":
            self._credit("plan")
        if tool == "analyze_error" and self.is_bug_task:
            self._credit("diagnose")
        if tool == "plan_tests":
            self._credit("test_design")
        if tool in {"preview_file_change", "preview_arani_source_change", "preview_structured_document_edit"}:
            self._credit("preview")
        if tool in {"safe_write_file", "patch_file", "safe_write_arani_source", "safe_write_structured_document_edit", "copy_path", "move_path", "organize_by_extension"}:
            self._implemented = True
            self._credit("implement")
        if self._implemented and tool in {"read_file", "read_file_range", "inspect_file", "discover_tests"}:
            self._credit("validate")
        if self._implemented and tool in {"run_pytest", "run_arani_pytest"}:
            self._tested = True
            self._credit("test")
        if self._tested and tool in {"read_file", "read_file_range", "inspect_file"}:
            self._credit("final_review")
        if self._implemented and tool == "verify_structured_document_edit":
            self._credit("validate")
            self._credit("final_review")
        return [stage for stage in self.completed if stage not in before]

    def _credit(self, stage: str) -> None:
        if stage not in self.completed:
            self.completed.append(stage)
            # Report evidence in workflow order rather than tool-call order.
            order = [
                "inspect", "locate", "plan", "diagnose", "test_design", "preview",
                "implement", "validate", "test", "final_review",
                "artifact_write", "artifact_readback",
            ]
            self.completed.sort(key=lambda item: order.index(item))

    def missing(self) -> list[str]:
        return [stage for stage in self.required if stage not in self.completed]


def user_authorized_desktop_control(task: str) -> bool:
    """Require explicit desktop/GUI control intent before mouse/keyboard actions."""
    return bool(re.search(
        r"\b(?:click|double.click|type\s+text|press\s+key|focus\s+window|"
        r"close\s+window|launch\s+app|screenshot|desktop\s+automation)\b",
        task or "",
        re.IGNORECASE,
    ))


def user_authorized_plugin_operations(task: str) -> set[str]:
    """Return only plugin operations explicitly requested by the user."""
    task = instruction_text(task)
    operations: set[str] = set()
    if re.search(r"\b(?:list|show|search|discover|check|validate|diagnose)\b.{0,40}\bplugins?\b", task, re.IGNORECASE):
        operations.add("list")
    if re.search(r"\b(?:create|build|make|write|add|author)\b.{0,60}\bplugin\b", task, re.IGNORECASE):
        operations.add("create")
    if re.search(r"\b(?:install|uninstall|remove|enable|disable|slot)\b.{0,60}\bplugin\b", task, re.IGNORECASE):
        operations.add("manage")
    return operations


def user_authorized_capability_operations(task: str) -> set[str]:
    """Return repository capability operations explicitly authorized by the user."""
    task = task or ""
    capability = r"(?:plugin|skill|mcp\s+server|mcp|capability|repo|repository|github)"
    operations: set[str] = set()
    if re.search(
        rf"\b(?:inspect|review|analyze|check)\b.{{0,80}}\b{capability}s?\b|"
        rf"\b{capability}s?\b.{{0,80}}\b(?:inspect|review|analyze|check)\b",
        task,
        re.IGNORECASE,
    ):
        operations.add("inspect")
    if re.search(
        rf"\b(?:install|add|onboard)\b.{{0,100}}\b{capability}s?\b|"
        rf"\b{capability}s?\b.{{0,100}}\b(?:install|add|onboard)\b",
        task,
        re.IGNORECASE,
    ):
        operations.update({"inspect", "install"})
    return operations
