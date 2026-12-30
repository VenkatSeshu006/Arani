"""
Arani Intent Router
Classifies user input before allowing tool execution, with zero-cost deterministic
fast paths for greetings, small talk, and clear social turns.
"""

import json
import re
from core.llm import AraniLLM
from core.workflow_evidence import instruction_text


# A correction consisting only of language names is a conversational follow-up.
_LANGUAGE = r"(?:english|hindi|telugu|tamil|kannada|malayalam|marathi|bengali|urdu|gujarati|punjabi|spanish|french|german|japanese|chinese)"
_LANGUAGE_FOLLOWUP = re.compile(
    rf"(?:no[,\s]+)?i (?:mean|meant)(?: like)?[,\s]+{_LANGUAGE}"
    rf"(?:[,\s]+(?:(?:and|or) )?{_LANGUAGE})*[.!?]*", re.I,
)

_CHAT_FAST_PATTERN = re.compile(
    r"^\s*(?:"
    r"hi+|hello+|hey+|heya|howdy|yo|sup|hiya|greetings|namaste|"
    r"good\s+(?:morning|afternoon|evening|night|day)|"
    r"(?:(?:cool|nice|great|ok|okay|alright|awesome),?\s+)?(?:thanks(?:\s+a\s+lot)?|thank\s+you(?:\s+so\s+much)?|thanx|thanq|thx|tnx|ty)|"
    r"ok|okay|alright|cool|nice|great|awesome|got\s+it|gotcha|sounds\s+(?:good|right|fair)|"
    r"understood|i\s+see|fair\s+enough|good\s+point|well\s+said|noted|appreciate\s+(?:it|that)|"
    r"(?:(?:ok|okay|alright|yes|yeah|yep|sure),?\s+)?(?:that\s+)?(?:makes\s+sen[sc]e|helps(?:\s+a\s+lot)?|works\s+for\s+me)|"
    r"how\s+are\s+you(?:\s+doing)?|what'?s\s+up|who\s+are\s+you|what(?:\s+is|'s)\s+your\s+name|"
    r"how\s+is\s+(?:everything|it)\s+going|tell\s+me\s+something\s+i\s+don'?t\s+know|"
    r"bye|goodbye|see\s+you|later|"
    r"tell\s+me\s+a\s+joke|joke|ignore\s+that|ingore\s+that|ingnre\s+that|never\s*mind"
    r")[\s!?.]*$",
    re.IGNORECASE,
)

_IMPERATIVE_REQUEST_PATTERN = re.compile(
    r"(?:\b(?:can|could|would|will)\s+you\b|\bplease\b|\bhelp\s+me\b|"
    r"\bi\s+(?:need|want)\s+(?:you\s+to|a\s+reminder|to\s+(?:build|create|fix|make|write|run|schedule))\b|"
    r"(?:^|[,.;]\s+)(?:create|build|make|write|add|edit|modify|update|fix|debug|run|execute|test|"
    r"refactor|delete|remove|search|find|check|open|launch|install|schedule|remind)\b|"
    r"\b(?:remind\s+me|set\s+(?:a\s+)?reminder)\b)",
    re.IGNORECASE,
)

# First-person bio, routine, or capability statements (e.g. "I wake up...", "also I am a freelancer. I can build things")
_SELF_CONTEXT_PATTERN = re.compile(
    r"^\s*(?:(?:also|and|btw|by\s+the\s+way|fyi|just\s+so\s+you\s+know|for\s+context)[, ]+)*"
    r"i(?:\s+(?:am|work|wake\s+up|start\s+my\s+day|attend|live|study|usually|normally|always|"
    r"sometimes|often|typically|generally|have\s+a|can\s+(?:build|make|code|write|design|create|"
    r"deliver|help|handle)|like\s+to|love\s+to|prefer\s+to|tend\s+to)|'m)\b",
    re.IGNORECASE,
)

_SCHEDULER_FAST_PATTERN = re.compile(
    r"\b(?:"
    r"remind\s+me\b|set\s+(?:a\s+)?reminder\b|(?:need|create|add)\s+(?:a\s+)?reminder\b|"
    r"schedule\s+(?:a\s+)?(?:task|job|reminder)\b|daily\s+reminder\b|"
    r"(?:create|add|set)\s+(?:a\s+)?(?:cron\s+job|scheduled\s+task|automation)\b"
    r")",
    re.IGNORECASE,
)

_WEB_RESEARCH_FAST_PATTERN = re.compile(
    r"\b(?:"
    r"(?:search|look\s+(?:up|for)|find|research|check|browse)\b.{0,80}\b(?:internet|web|online|google|duckduckgo|website|webpage)\b|"
    r"(?:search\s+(?:(?:in|on)\s+)?(?:the\s+)?(?:web|internet)|web\s+search|look\s+up\s+online)\b"
    r")",
    re.IGNORECASE,
)

_SEARCH_REQUEST_PATTERN = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay|please|can\s+you|could\s+you|would\s+you)\s*,?\s*)*"
    r"(?:search(?:\s+(?:for|about|up))?|look\s+up|google|find\s+out(?:\s+about)?|research)\b",
    re.IGNORECASE,
)

_DEEP_RESEARCH_PATTERN = re.compile(
    r"\b(?:in\s+detail|detailed|in[- ]depth|thorough(?:ly)?|comprehensive|deep\s+dive|deep(?:er)?\s+research)\b",
    re.IGNORECASE,
)

_ACTION_HINT_PATTERN = re.compile(
    r"\b(?:read|write|create|build|make|add|edit|modify|update|fix|debug|run|test|pytest|search|"
    r"find|list|inspect|analyze|calculate|compute|schedule|scheduled|cron|reminder|reminders|remember|recall|"
    r"forget|delete|skill|integrate|port|import|fetch|render|generate|export|"
    r"file|files|folder|folders|project|projects|workspace|git|diff|inside|contents?)\b",
    re.IGNORECASE,
)

_FILE_OR_PATH_PATTERN = re.compile(
    r"(?:[A-Za-z]:\\|\b\w+\.(?:py|js|ts|jsx|tsx|json|yaml|yml|toml|md|txt|csv|sh|ps1|html|css|sql)\b)",
    re.IGNORECASE,
)

_WORKSPACE_CODING_TASK_PATTERN = re.compile(
    r"(?:"
    r"\b(?:create|write|make|build|add|edit|modify|update|fix|debug|run|execute|test|refactor|delete|remove)\b"
    r".{0,80}\b(?:python|script|file|files|code|function|method|class|module|program|project|app|application|dashboard|website|pytest|tests?|workspace|\w+\.(?:py|js|ts|jsx|tsx|json|yaml|yml|toml|md|txt|csv|sh|ps1))\b|"
    r"\b(?:list|show|read|open|inspect|view|check|tell\s+(?:me\s+)?what(?:'s|\s+is|\s+we)?)\b"
    r".{0,80}\b(?:files?|folders?|director(?:y|ies)|projects?|workspace|repo|repository|codebase|inside\s+\S+|\w+\.(?:py|js|ts|jsx|tsx|json|yaml|yml|toml|md|txt|csv|sh|ps1))\b|"
    r"\b(?:what(?:'s|\s+is)|show)\s+inside\b|"
    r"\b(?:git\s+(?:status|diff|log)|run\s+pytest|check\s+syntax)\b|"
    r"[A-Za-z]:\\[^\s]+"
    r")",
    re.IGNORECASE,
)

# Desktop automation pattern - detects explicit GUI/desktop/OCR automation requests
_DESKTOP_AUTOMATION_PATTERN = re.compile(
    r"\b(?:"
    r"screenshot|capture\s+(?:the\s+)?screen|take\s+a\s+screenshot|"
    r"(?:left|right|middle|double)?\s*click\s+(?:on|at|the)?|"
    r"move\s+mouse|mouse\s+(?:move|click|drag)|"
    r"keyboard\s+(?:type|press|hotkey)|press\s+(?:key|hotkey)|"
    r"type\s+[\"'][^\"']+[\"']|(?:type|press)\s+.{1,40}\bon\s+keyboard\b|"
    r"ocr|extract\s+text\s+from|read\s+text\s+from\s+(?:image|screen|screenshot)|"
    r"ui\s+automation|desktop\s+automation|automation\s+sequence"
    r")\b",
    re.IGNORECASE,
)

# Advanced desktop automation pattern - window management, app launching
_ADVANCED_DESKTOP_PATTERN = re.compile(
    r"\b(?:"
    r"(?:focus|minimize|maximize|resize|close)\s+(?:all\s+|the\s+|a\s+)?(?:[a-z0-9_.-]+\s+)?(?:windows?|app|application)|"
    r"(?:launch|start|open)\s+(?:the\s+)?(?:app|application|program|notepad|calc|calculator|chrome|edge|code|terminal|cmd|powershell)\b|"
    r"(?:get|list|show)\s+(?:all\s+)?(?:running\s+)?processes|"
    r"capture\s+(?:the\s+)?(?:active\s+|named\s+)?window|capture\s+window\s+by\s+title|"
    r"(?:find|recognize|identify)\s+(?:ui|visual|screen)\s+element"
    r")\b",
    re.IGNORECASE,
)

# Document generation pattern - presentations, spreadsheets, and Word documents
_DOCUMENT_GENERATION_PATTERN = re.compile(
    r"\b(?:"
    r"(?:turn|convert)\b.{0,60}\binto (?:a )?word (?:report|document)\b|"
    r"(?:create|write|draft|generate|make|build|prepare|give\s+me|need|want)\b.{0,60}\b(?:slides?|word report|presentation|powerpoint|pptx|ppt|slide\s+deck|spreadsheet|workbook|xlsx|excel|word\s+doc(?:ument)?|docx)\b|"
    r"(?:add|insert)\s+(?:a\s+|an\s+)?(?:title\s+|text\s+|chart\s+)?(?:slide|chart|graph|formula)|"
    r"(?:format|style)\s+(?:cell|cells|spreadsheet|range)(?:\s+in\s+\w+)?"
    r")\b",
    re.IGNORECASE,
)

# Web automation pattern - sessions, forms, workflows
_WEB_AUTOMATION_PATTERN = re.compile(
    r"\b(?:"
    r"(?:create|manage|save|load)\s+(?:a\s+)?(?:new\s+)?(?:web\s+|http\s+)?(?:session|cookies?)|"
    r"(?:fill(?:\s+and\s+submit)?|submit|extract|get)\s+(?:a\s+|the\s+)?(?:web\s+|html\s+)?form(?:\s+fields)?|"
    r"(?:create|execute|run)\s+(?:a\s+|an\s+)?(?:web\s+|automation\s+)?workflow|"
    r"(?:navigate|go)\s+to\s+\S+|"
    r"(?:capture|compare|verify)\s+(?:before(?:\s+and\s+|\s*/\s*)after\s+)?screenshots?|"
    r"(?:retry|handle)\s+(?:timeout|network)\s+(?:error|errors)?"
    r")\b",
    re.IGNORECASE,
)


def outer_request(text: str) -> dict | None:
    """Resolve the requested operation before looking at words in its subject."""
    request = re.sub(r"^(?:(?:hey|hi|arani|please|can you|could you|would you)[, ]+)+",
                     "", instruction_text(text).strip(), flags=re.I)
    # A leading search prohibition constrains the following local request.
    # Keep the original prompt intact for execution.
    no_web = re.match(
        r"^(?:don['\u2019]?t|do not|never)\s+(?:search|browse|use)\s+(?:the\s+)?(?:web|internet|online)"
        r"\s*(?:[,;.!]|\b(?:but|instead)\b)\s*(?:(?:just|only|please|instead|but)\s+)*",
        request, re.I,
    )
    if no_web:
        request = request[no_web.end():]
    negated = re.match(r"^(?:don['\u2019]?t|do not|never)\s+", request, re.I)
    explanation = re.match(
        r"^(?:explain|teach me|how (?:to|do i|can i|would i|does)|"
        r"what (?:does|would)|why (?:did|does|would)|"
        r"(?:what(?: is|'s|’s) (?:the )?)?difference between)\b", request, re.I,
    )
    if negated or explanation:
        # A second clause can change the intent. No single keyword in either
        # clause should authorize an action or a public lookup.
        if re.search(r"(?:[,;.!?]|\b(?:then|also|instead|but|and please))\s+(?:please\s+)?"
                     r"(?:check|open|launch|install|set|remind|" + _ACTION_HINT_PATTERN.pattern + r")\b", request, re.I):
            return {"intent": "CLARIFY", "reason": "Mixed instructions."}
        if negated:
            return {"intent": "QUESTION", "reason": "Negated instruction."}
        if not _FILE_OR_PATH_PATTERN.search(request) and not re.search(
            r"https?://|\b(?:my|our) (?:inbox|calendar|account|emails?|files?|repo|workspace)\b", request, re.I
        ):
            return {"intent": "QUESTION", "reason": "Explanation requested."}

    local = _FILE_OR_PATH_PATTERN.search(request) or re.search(
        r"\b(?:codebase|workspace|repo|repository|git (?:log|diff|status)|"
        r"(?:my|our|this|local|current) (?:project|files?|folders?|changes|commits?))\b", request, re.I,
    )
    if (local and re.match(r"^(?:review|inspect|check|search|find|look up|look for|show|list|read)\b", request, re.I)
            and not re.search(r"https?://|\b(?:github|online|internet|web)\b", request, re.I)):
        return {"intent": "TASK", "feature": "coding", "reason": "Local workspace lookup.",
                "no_web": bool(no_web)}
    if no_web:
        return {"intent": "CLARIFY", "reason": "Mixed instructions."}
    return None


class AraniRouter:
    VALID_INTENTS = {"CHAT", "QUESTION", "TASK", "CLARIFY"}
    VALID_FEATURES = frozenset({
        "web_research",
        "web_research_deep",
        "connected_services",
        "coding",
        "files",
        "document_generation",
        "desktop_automation",
        "advanced_desktop",
        "web_automation",
        "scheduler",
        "plugins",
        "skills",
    })

    def __init__(self, llm: AraniLLM | None = None):
        self._llm = llm

    @property
    def llm(self) -> AraniLLM:
        if self._llm is None:
            self._llm = AraniLLM(role="router")
        return self._llm

    @llm.setter
    def llm(self, value) -> None:
        self._llm = value

    def classify(self, user_input: str) -> dict:
        """Classify user input into a safe routing category."""
        text = str(user_input or "").strip()
        # Wrap return with deterministic lane (L0..L4)
        res = self.match_rules(text) or self._classify_inner(text)
        res.setdefault("fallback", False)
        res.setdefault("lane", self.assign_lane(res, text))
        return res

    @staticmethod
    def assign_lane(result: dict, text: str) -> str:
        intent = str(result.get("intent", "")).upper()
        feature = str(result.get("feature", "")).lower()
        if intent in {"CHAT", "QUESTION", "CLARIFY"}:
            return "L0"
        if feature == "web_research":
            return "L1"
        if feature == "web_research_deep":
            return "L2"
        from core.workflow_evidence import DeveloperStageTracker
        if DeveloperStageTracker(text).is_greenfield:
            return "L3"
        return "L4"

    def match_rules(self, text: str) -> dict | None:
        """Return a deterministic route or let the caller choose one classifier."""
        if not text:
            return {"intent": "CLARIFY", "reason": "Empty input."}

        # Zero-latency deterministic CHAT path (never wastes multi-agent pipelines on 'hi')
        if _CHAT_FAST_PATTERN.match(text) or _LANGUAGE_FOLLOWUP.fullmatch(text.strip()):
            return {"intent": "CHAT", "reason": "Greeting or casual social interaction."}

        if route := outer_request(text):
            return None if route["intent"] == "CLARIFY" else route

        # Deterministic scheduler / reminder path -> TASK
        instruction = instruction_text(text)
        if _SCHEDULER_FAST_PATTERN.search(instruction) or re.search(
            r"\bwhat\b.{0,30}\b(?:scheduled\s+tasks?|reminders?|jobs?)\b", instruction, re.IGNORECASE
        ):
            return {"intent": "TASK", "feature": "scheduler", "reason": "Scheduled task or reminder request."}

        from integrations.plugins.manager import plugin_command
        if plugin_command(text):
            return {"intent": "TASK", "feature": "plugins", "reason": "Local plugin management."}
        # Deterministic plugin creation / installation path -> TASK
        if re.search(
            r"\b(?:create|build|make|install|uninstall|enable|disable)\b.{0,60}\b(?:plugin|github|repo|repository)\b",
            instruction,
            re.IGNORECASE,
        ):
            return {"intent": "TASK", "feature": "plugins", "reason": "Plugin creation or management request."}

        # Deterministic skill creation / authoring path -> TASK
        if re.search(
            r"\b(?:create|build|make|save|learn)\b.{0,60}\bskill\b",
            instruction,
            re.IGNORECASE,
        ):
            return {"intent": "TASK", "feature": "skills", "reason": "Skill creation or authoring request."}

        # Deterministic file-task path -> TASK (skips 0.5B LLM intent call)
        from core.pi_runtime import _FILE_TASK_RE
        if _FILE_TASK_RE.search(text):
            return {"intent": "TASK", "feature": "files", "reason": "Deterministic file task."}

        # Memory / past-session recall questions -> QUESTION (answered from Codex + hybrid_recall without mutating tools)
        if re.match(
            r"^\s*(?:(?:do|don'?t|can|can'?t|could|couldn'?t|would|wouldn'?t)\s+you\s+(?:remember|recall|know)|"
            r"remember\s+(?:my|our|what|when|which|that)|"
            r"did\s+(?:we|i|you)|have\s+(?:we|i|you)|"
            r"what\s+(?:are|were|is)\s+my\s+(?:freelance\s+)?(?:skills?|services?|offer|portfolio|background|preferences?))\b",
            text,
            re.IGNORECASE,
        ):
            return {"intent": "QUESTION", "reason": "Memory or past-session recall question."}

        # Live-data queries against personal connected services/stores -> tool-enabled TASK.
        # Require a personal/account cue for generic service names (github/linear/slack/etc.) so
        # public web queries and conceptual questions fall through to web_research or the LLM router.
        _has_personal_cue = bool(
            re.search(
                r"\b(?:my|our|connected|access|sync|crm|pipeline|deals?|contacts?|leads?|inbox|"
                r"unread\s+(?:e-?mails?|mails?)|bills?|renewals?|deliver(?:y|ies)|deadlines?|"
                r"watchlists?|connectors?|connections?)\b",
                text,
                re.IGNORECASE,
            )
        )
        _is_public_web_query = bool(
            re.search(r"\b(?:trending|popular|top\s+\d+|latest\s+(?:news|projects?|repos?|releases?))\b", text, re.IGNORECASE)
            and not re.search(r"\b(?:my|our|connected|access|sync)\b", text, re.IGNORECASE)
        )
        if (
            not _is_public_web_query
            and _has_personal_cue
            and re.search(
                r"\b(?:summari[sz]e|list|show|check|fetch|pull|sync|read|count|get|find|how\s+many|"
                r"what(?:'s|\s+is|\s+are)|which|do\s+you\s+have\s+(?:access|connection)|can\s+you\s+(?:see|access|read|find)|"
                r"status\s+of|update|track)\b",
                text,
                re.IGNORECASE,
            )
            and re.search(
                r"\b(?:notion|crm|pipeline|deals?|contacts?|leads?|inbox|unread\s+(?:e-?mails?|mails?)|"
                r"bills?|renewals?|deliver(?:y|ies)|deadlines?|watchlists?|connectors?|connections?|"
                r"gmail|slack|github|linear|calendar|workspaces?)\b",
                text,
                re.IGNORECASE,
            )
            and not re.search(r"\b(?:how\s+(?:to|do\s+i)|explain|what\s+is\s+(?:a|an)\b)", text, re.IGNORECASE)
        ):
            return {"intent": "TASK", "feature": "connected_services", "reason": "Live connected-service data query requires tool execution."}

        # Require a control verb or an explicit browser/tab/playback inspection query (never just "next", "quality", "resume").
        command = re.sub(r"^(?:(?:hey|arani|please|can you|could you|would you|help me)[, ]+)*", "",
                         text.strip(), flags=re.I)
        _browser_target = re.search(
            r"\b(?:brave|chrome|edge|firefox|browser|netflix|youtube|spotify|prime video|"
            r"hotstar|disney|vlc|tabs?|full[- ]?screen|volume|movie|trailer|video|songs?|"
            r"playlist|playback|music|window)\b",
            command,
            re.I,
        )
        _is_tab_inspect = (
            bool(_browser_target)
            and bool(re.search(r"\b(?:tabs?|playing|playback|audio)\b", command, re.I))
            and bool(re.search(r"\b(?:see|check|list|count|show|tell|inspect|how\s+many|what)\b", command, re.I))
            and not re.search(r"\b(?:how\s+(?:to|do\s+i)|explain|what\s+is\s+(?:a|an)\b)", command, re.I)
        )
        if (not _ADVANCED_DESKTOP_PATTERN.search(command)
                and _browser_target
                and (
                    _is_tab_inspect
                    or re.match(
                        r"^(?:(?:that|the) (?:currently )?playing|open|play|pause|resume|stop|mute|unmute|switch|focus|click|close|adjust|set|"
                        r"change|turn|put|add|go to|control|skip|rewind|maximize|minimize|full[- ]?screen)\b",
                        command, re.I,
                    )
                )):
            return {"intent": "TASK", "feature": "desktop_automation", "reason": "Browser or media control request requires tool execution."}

        # Explicit prospect/client batch research & proposal prep -> deep research TASK
        if re.search(
            r"\b(?:prepare|build|create|compile|draft)\b.{0,50}\b(?:batch|list|shortlist|tracker|csv|playbook|proposals?|outreach)\b",
            text,
            re.IGNORECASE,
        ) and re.search(r"\b(?:clients?|prospects?|leads?|web|online|research)\b", text, re.IGNORECASE):
            return {"intent": "TASK", "feature": "web_research_deep", "reason": "Client prospect research and proposal batch requested."}

        # Explicit search / lookup / deep-research requests -> web_research_deep or web_research fast path
        if (
            (_SEARCH_REQUEST_PATTERN.search(text) or re.search(r"\bdeep(?:er)?\s+research\b", text, re.IGNORECASE))
            and not _FILE_OR_PATH_PATTERN.search(text)
            and not _WORKSPACE_CODING_TASK_PATTERN.search(text)
            and not re.search(r"\b(?:codebase|repo|repository|workspace|project|files?|folders?)\b", text, re.IGNORECASE)
        ):
            if _DEEP_RESEARCH_PATTERN.search(text):
                return {"intent": "TASK", "feature": "web_research_deep", "reason": "Deep research request."}
            return {"intent": "TASK", "feature": "web_research", "reason": "Search request detected."}

        # Current-year / live-fact / trending queries ("delimitation bill 2026", "trending projects on github today") -> web_research TASK
        if (
            re.search(
                r"\b(?:202[5-9]|latest|recent|trending|this\s+week|last\s+hour)\b",
                text,
                re.IGNORECASE,
            )
            and not re.search(r"\b(?:time|date)\b", text, re.IGNORECASE)
            and not _WORKSPACE_CODING_TASK_PATTERN.search(text)
            and not _DOCUMENT_GENERATION_PATTERN.search(text)
        ):
            return {"intent": "TASK", "feature": "web_research", "reason": "Current or live-information query."}

        # Instant deterministic QUESTION path for conceptual / informational / self-knowledge queries
        if (
            len(text) <= 300
            and not _ACTION_HINT_PATTERN.search(text)
            and not _FILE_OR_PATH_PATTERN.search(text)
            and re.match(
                r"^\s*(?:(?:hey|hi|ok|okay|please|can\s+you|could\s+you)\s*,?\s*)*"
                r"(?:what(?:'s|\s+is|\s+are|\s+the)?|why(?:'s|\s+is|\s+are|\s+does|\s+do)?|"
                r"how\s+(?:does|do|can|to)|explain|define|difference\s+between|"
                r"teach\s+me(?:\s+about)?|walk\s+me\s+through|"
                r"tell\s+me\s+(?:about|what|how|why))\b",
                text,
                re.IGNORECASE,
            )
        ):
            return {"intent": "QUESTION", "reason": "Conceptual or informational question."}

        # Feasibility / capability / status questions -> QUESTION
        if re.search(
            r"(?:can\s+you\s+do\s+(?:that|this)|is\s+(?:that|this)\s+possible|"
            r"can\s+you\s+help\s+(?:me\s+)?with\s+(?:that|this)|would\s+you\s+be\s+able\s+to\s+do\s+(?:that|this)|"
            r"how\s+is\s+(?:my|the)\b.{0,40}\b(?:doing|working|running))\b",
            text,
            re.IGNORECASE,
        ) and not _FILE_OR_PATH_PATTERN.search(text):
            return {"intent": "QUESTION", "reason": "Capability, feasibility, or status question."}

        # Also handle explicit Arani self-introspection / setup / plugin-list questions
        if re.search(
            r"(?:^\s*(?:(?:okay|ok|alright|so|hey|hi),?\s*)*(?:tell\s+me\s+(?:what|about|how)|"
            r"how\s+(?:do|can)\s+i\s+(?:set\s+(?:that|it|this)\s+up|configure|enable|add)|"
            r"what\s+(?:skills|tools|channels|plugins|models)\s+do\s+you\s+have)|"
            r"\bdo\s+we\s+have\s+(?:any\s+)?(?:skills|tools|channels|plugins|integrations)\b)",
            text,
            re.IGNORECASE,
        ) and not _FILE_OR_PATH_PATTERN.search(text):
            return {"intent": "QUESTION", "reason": "Arani capability, plugin, or setup question."}

        # General knowledge compare/summarize/describe/list requests -> QUESTION
        if (
            len(text) <= 300
            and re.match(
                r"^\s*(?:(?:hey|hi|ok|okay|please|can\s+you|could\s+you|would\s+you)\s*,?\s*)*"
                r"(?:compare|summari[sz]e|describe|list\s+(?:\d+|some|a\s+few))\b",
                text,
                re.IGNORECASE,
            )
            and not _FILE_OR_PATH_PATTERN.search(text)
            and not re.search(r"\b(?:file|files|folder|folders|project|workspace|repo|codebase|directory)\b", text, re.IGNORECASE)
        ):
            return {"intent": "QUESTION", "reason": "General knowledge request."}

        # Desktop automation path - instant TASK for UI automation
        if _DESKTOP_AUTOMATION_PATTERN.search(text):
            return {"intent": "TASK", "feature": "desktop_automation", "reason": "Desktop automation request detected."}

        # Advanced desktop automation path - window management, app launching
        if _ADVANCED_DESKTOP_PATTERN.search(text):
            return {"intent": "TASK", "reason": "Advanced desktop automation request detected.", "feature": "advanced_desktop"}

        # Document generation path - presentations and spreadsheets
        if _DOCUMENT_GENERATION_PATTERN.search(text):
            return {"intent": "TASK", "reason": "Document generation request detected.", "feature": "document_generation"}

        # Web automation path - forms, workflows, sessions
        if _WEB_AUTOMATION_PATTERN.search(text):
            return {"intent": "TASK", "reason": "Web automation request detected.", "feature": "web_automation"}

        # Workspace, file, and coding operations - instant TASK
        if _WORKSPACE_CODING_TASK_PATTERN.search(text):
            return {"intent": "TASK", "feature": "coding", "reason": "Workspace or coding task detected."}

        if re.search(r"\b(?:search|look up|find) (?:for )?(?:the )?(?:latest )?news\b", text, re.I):
            return {"intent": "TASK", "feature": "web_research", "reason": "News lookup requested."}

        # First-person bio / routine / capability statement without an imperative request -> CHAT
        if (
            _SELF_CONTEXT_PATTERN.search(text)
            and not _FILE_OR_PATH_PATTERN.search(text)
            and not _IMPERATIVE_REQUEST_PATTERN.search(text)
            and "?" not in text
        ):
            return {"intent": "CHAT", "reason": "Personal context or routine statement.", "fallback": False}
        return None

    def _classify_inner(self, text: str) -> dict:
        system_prompt = """
You are Arani's intent classification system.

Classify the user's input into exactly one intent and one optional feature:

Intents:
- CHAT: Greetings, thanks, jokes, small talk, or personal bio/routine statements (e.g., "Hi", "I am a freelancer and I can build things", "I wake up at 9 am").
- QUESTION: Stable explanations, comparisons, or conceptual advice needing no live web lookup or tools (e.g., "What is Python?", "How does a hash table work?", "Compare linear algebra and calculus").
- TASK: Actual requests to do work or fetch live info using tools: current web research, checking the user's connected accounts, coding/files, documents, desktop control, scheduling, or plugins/skills.
- CLARIFY: Ambiguous or incomplete action requests.

Features (only when intent is TASK; otherwise "none"):
web_research | web_research_deep | connected_services | coding | files | document_generation | desktop_automation | advanced_desktop | web_automation | scheduler | plugins | skills | none

Contrasting examples:
- "I am a freelancer, I can build solutions" -> {"intent":"CHAT","feature":"none","reason":"Self-description, not a request."}
- "Top 3 trending repos on GitHub today" -> {"intent":"TASK","feature":"web_research","reason":"Public live web query."}
- "Do you have access to my Notion workspace?" -> {"intent":"TASK","feature":"connected_services","reason":"Personal connected account query."}
- "Fix the bug in app.py" -> {"intent":"TASK","feature":"coding","reason":"Workspace code edit."}
- "Which Slack features help async teams?" -> {"intent":"QUESTION","feature":"none","reason":"General conceptual question."}

Return exactly one JSON object:
{"intent": "CHAT", "feature": "none", "reason": "Brief explanation"}
"""

        prompt = f"Classify this user input:\n\n{text}"

        try:
            response = self.llm.generate(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=0.0,
                max_tokens=120,
            )

            result = self._parse_response(response)

            if result is None:
                return self._fallback_classify(text, "The classifier returned an invalid response.")

            intent = str(result.get("intent", "")).upper()

            if intent not in self.VALID_INTENTS:
                return self._fallback_classify(text, "Unknown intent returned by classifier.")

            if intent == "CLARIFY" and not self._is_vague_request(text):
                return {"intent": "CHAT", "reason": "Conversational message without an ambiguous task."}

            out = {
                "intent": intent,
                "reason": result.get("reason", ""),
            }
            feature = str(result.get("feature") or "").strip().lower()
            if intent == "TASK" and feature in self.VALID_FEATURES:
                out["feature"] = feature
            return out

        except Exception as exc:
            return {
                "intent": "CLARIFY",
                "reason": f"Intent classification failed: {exc}",
            }

    @staticmethod
    def _fallback_classify(text: str, default_reason: str) -> dict:
        """Deterministic fallback when the classifier output is missing or invalid."""
        if route := outer_request(text):
            return {**route, "fallback": True}
        if _WEB_RESEARCH_FAST_PATTERN.search(text):
            return {"intent": "TASK", "feature": "web_research", "reason": "Web research request detected.", "fallback": True}
        is_self_context = bool(
            _SELF_CONTEXT_PATTERN.search(text)
            and not _IMPERATIVE_REQUEST_PATTERN.search(text)
            and not _FILE_OR_PATH_PATTERN.search(text)
            and "?" not in text
        )
        if is_self_context:
            return {"intent": "CHAT", "reason": "Personal context or routine statement fallback.", "fallback": True}
        if _ACTION_HINT_PATTERN.search(text) or _FILE_OR_PATH_PATTERN.search(text):
            return {"intent": "TASK", "feature": "coding", "reason": "Action or file reference detected in fallback.", "fallback": True}
        if re.search(r"\b(?:joke|ignore|ingore|ingnre|nevermind|never\s+mind)\b", text, re.IGNORECASE):
            return {"intent": "CHAT", "reason": "Casual chat or cancel turn fallback.", "fallback": True}
        if "?" in text or re.search(
            r"\b(?:tell\s+(?:me|what)|what(?:'s|\s+is|\s+are|\s+the)?|how\s+(?:many|much|do|does|can|to)|"
            r"why|who|when|where|which|you\s+know\b|can\s+you\s+(?:tell|explain)|could\s+you\s+(?:tell|explain)|"
            r"explain|is\s+there|are\s+there|date|time|agents?|skills?|plugins?)\b",
            text,
            re.IGNORECASE,
        ):
            return {"intent": "QUESTION", "reason": "Informational query fallback.", "fallback": True}
        if not is_self_context and AraniRouter._is_vague_request(text):
            return {"intent": "CLARIFY", "reason": default_reason, "fallback": True}
        return {"intent": "CHAT", "reason": "Conversational message fallback.", "fallback": True}

    @staticmethod
    def _is_vague_request(text: str) -> bool:
        """Return True only when a message looks like an ambiguous/incomplete task rather than normal chat."""
        s = str(text or "").strip()
        if not s:
            return True
        if _ACTION_HINT_PATTERN.search(s) or _FILE_OR_PATH_PATTERN.search(s):
            return True
        if re.search(r"\b(?:do|handle|check|change|open|start|stop)\s+(?:it|that|this)\b", s, re.IGNORECASE):
            return True
        return len(s.split()) <= 2

    @staticmethod
    def _parse_response(response: str) -> dict | None:
        """Parse classifier JSON output, recovering clean JSON from prose or code fences."""
        text = str(response or "").strip()
        if not text:
            return None

        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        try:
            result = json.loads(text)
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            pass

        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            try:
                result = json.loads(match.group(0))
                if isinstance(result, dict):
                    return result
            except json.JSONDecodeError:
                return None

        return None
