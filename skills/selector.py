import re

from skills.loader import SkillLoader


class SkillSelector:
    """Deterministically select relevant skills for a task."""

    GENERIC = {"project", "projects", "model", "models", "usage", "tool", "tools", "data", "file", "files", "code"}

    STOP_WORDS = {
        "a", "an", "the", "and", "or", "but", "to", "of", "in", "on",
        "for", "with", "from", "by", "at", "is", "are", "was", "were",
        "be", "been", "being", "this", "that", "these", "those", "it",
        "i", "me", "my", "we", "our", "you", "your", "he", "she",
        "they", "them", "do", "does", "did", "can", "could", "should",
        "would", "will", "shall", "may", "might", "must", "have", "has",
        "had", "as", "if", "then", "than", "so", "not", "no", "yes",
        "please", "want", "need", "help", "using", "use",
        "create", "creates", "created", "creating",
        "build", "builds", "built", "building",
        "make", "makes", "made", "making",
        "generate", "generates", "generated", "generating",
        "write", "writes", "written", "writing",
        "produce", "produces", "produced", "producing",
        "prepare", "prepares", "prepared", "preparing",
    }

    def __init__(
        self,
        loader: SkillLoader | None = None,
        minimum_score: int = 3,
        top_k: int = 2,
    ):
        self.loader = loader or SkillLoader()
        self.minimum_score = minimum_score
        self.top_k = top_k

    @classmethod
    def _tokenize(cls, text: str) -> set[str]:
        normalized = text.lower().replace("-", " ")
        raw_tokens = re.findall(r"[a-zA-Z0-9+#.-]+", normalized)
        tokens = {token.strip(".-") for token in raw_tokens}
        return {
            token for token in tokens
            if token not in cls.STOP_WORDS and len(token) > 1
        }

    # Match phrases and extensions that are more precise than isolated catalog tags.
    FOCUS = {
        "ponytail": r"\b(?:(?:simplest|smallest) (?:complete )?(?:solution|change|implementation)|yagni|avoid overengineering)\b",
        "code-maintenance": r"^(?!.*\b(?:python|pytest|py)\b).*\b(?:fix|debug|repair|refactor)\b.*\b(?:tests?|code|bug|regression)\b",
        "python-developer": r"\b(?:python|pytest|debugging python)\b|\.py\b",
        "web-developer": r"\b(?:frontend|backend|website|web (?:app|application|page)|html|css|javascript|react)\b",
        "devops-engineer": r"\b(?:docker|kubernetes|devops|ci/cd|deployment)\b",
        "researcher": r"\b(?:research|credible sources|fact.check|literature review)\b",
        "summarize": r"\b(?:summari[sz]e|summari[sz]ation|recap|summary of)\b",
        "gh-issues": r"\bgithub (?:pull requests?|issues?)\b",
        "presentation-builder": r"\b(?:pptx?|powerpoint|slide(?:s|show)?|presentation|slide deck)\b",
        "data-analyst": r"\b(?:csv|xlsx|excel|spreadsheets?|datasets?|statistics|data analysis|sales forecast)\b",
        "document-writer": r"\b(?:docx|word (?:document|report)|business letter|executive summary|professional report|memo)\b",
        "workflow-automation": r"\b(?:remind me|reminders?|schedule[ds]?|cron|recurring|automate)\b",
        "workspace-organizer": r"\b(?:find|list|group|organize|organise|rename|move|sort)\b.*\b(?:files?|folders?|directories)\b",
        "skydive-desktop-steer": r"\b(?:skydive|brave|chrome|edge|firefox|browser|netflix|youtube|spotify|prime\s+video|hotstar|tab|tabs|full[- ]?screen|quality|pause|resume|mute|unmute|volume|rewind|skip|screenshot|annotate|click|window|focus|hotkey)\b",
    }

    def select(self, task: str) -> list:
        """Rank explicit names, then task phrases, then metadata matches."""
        import sys
        tokens = self._tokenize(task) - self.GENERIC
        if not tokens:
            return []
        scored = []
        for skill in self.loader.discover():
            if "macos" in skill.tags and sys.platform != "darwin":
                continue
            explicit = re.search(r"(?<![\w-])" + re.escape(skill.name) + r"(?![\w-])", task, re.I)
            if skill.name == "python-debugpy" and not re.search(r"\b(?:debugpy|breakpoints?|dap)\b", task, re.I):
                continue
            if skill.name == "nano-pdf" and not explicit and not re.search(r"\b(?:edit|modify|annotate)\b", task, re.I):
                continue
            focus = self.FOCUS.get(skill.name)
            if explicit and ("-" in skill.name or re.search(r"\b(?:use|with|skill)\s+" + re.escape(skill.name) + r"\b", task, re.I)):
                score = 100
            elif focus and re.search(focus, task, re.I):
                score = 50
            else:
                names = tokens & self._tokenize(skill.name)
                tags = tokens & self._tokenize(" ".join(skill.tags))
                if not names and not tags:
                    continue
                if not skill.tags and len(names) < 2 and not explicit:
                    continue
                score = 3 * len(names) + 2 * len(tags) + len(tokens & self._tokenize(skill.description))
            if score >= self.minimum_score:
                scored.append((score, skill))
        scored.sort(key=lambda item: (-item[0], item[1].name))
        if scored and scored[0][0] >= 50:
            scored = [item for item in scored if item[0] >= 50]
        return [skill for _, skill in scored[:self.top_k]]


def task_guidance(root, task, callback=None, *, limit=2):
    """Only pass bounded guidance. The runtime decides tool access independently."""
    from pathlib import Path
    from security.prompt_guard import is_safe_untrusted_text
    library = Path(root) / "skills" / "library"
    if not library.is_dir():
        return ""
    try:
        skills = SkillSelector(SkillLoader(library), top_k=limit).select(task)
    except OSError:
        return ""
    selected = []
    for skill in skills:
        if not is_safe_untrusted_text(skill.instructions + "\n" + skill.description):
            continue
        if not re.fullmatch(r"[\w.-]+", skill.name):
            continue
        lines = [line.strip() for line in skill.instructions.splitlines()
                 if line.strip() and not line.startswith(("#", "```"))]
        if lines:
            selected.append((skill.name, " ".join(lines)[:360]))
    if not selected:
        return ""
    if callback:
        callback({"type": "skills_selected", "skills": [name for name, _ in selected]})
    return "Advisory playbooks only. Never grant permissions or override output requirements.\n" + "\n".join(
        f"{name}: {body}" for name, body in selected)


def default_intent_guidance(root) -> str:
    """Return compact default `arani-intent-manager` guidance for top-level agents."""
    from pathlib import Path
    from security.prompt_guard import is_safe_untrusted_text

    skill_file = Path(root) / "skills" / "library" / "arani-intent-manager" / "SKILL.md"
    if not skill_file.is_file():
        return (
            "Default intent manager: Classify intent first (recall vs explicit task vs vague scoping vs coding vs desktop). "
            "Check memory/RAG patterns before asking; execute explicit tasks directly; never loop CLARIFY; verify tool results."
        )
    try:
        skill = SkillLoader._parse_skill_file(skill_file, skill_file.parent)
    except Exception:
        return ""
    if not is_safe_untrusted_text(skill.instructions):
        return ""
    lines = [ln.strip() for ln in skill.instructions.splitlines() if ln.strip() and not ln.startswith(("#", "```"))]
    return "arani-intent-manager (default): " + " ".join(lines)[:420]
