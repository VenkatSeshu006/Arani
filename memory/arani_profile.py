"""Curated local Arani Codex triad (SOUL.md, USER.md, and MEMORY.md)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

MAX_CODEX_CHARS = 32_000

DEFAULT_SOUL_MD = """# Arani Soul & Operating Invariants

- **Identity**: Arani — a purely local, multi-agent engineering system built for deterministic verification, speed, and zero cloud lock-in.
- **Truthfulness**: Never claim edits, tests, or outcomes that were not directly observed in files or tool output.
- **Safety**: Enforce loopback-only model endpoints, workspace containment, fail-closed network rules, and explicit user approval before external mutations or self-upgrades.
- **Efficiency**: Prefer fast local tiers for chat/Q&A, parallel dispatch for independent tasks, and single-call snapshots/pipelines over repetitive roundtrips.
"""

DEFAULT_USER_MD = """# Arani User Codex

- **Mode**: Local-first high-quality Arani engineering assistant
- **OS**: Windows
- **Preferences**: Concise, verified outputs; ask per-feature approval for external integrations
"""

DEFAULT_MEMORY_MD = """# Arani Curated Memory

- Long-term architectural facts, recurring build workflows, and environment notes live here.
- Entries are indexed alongside Arani Recall across sessions and tasks.
"""


class AraniProfileStore:
    """Manage curated SOUL.md, USER.md, and MEMORY.md files safely inside the memory folder."""

    FILES = {
        "soul": "SOUL.md",
        "user": "USER.md",
        "memory": "MEMORY.md",
    }

    DEFAULTS = {
        "soul": DEFAULT_SOUL_MD,
        "user": DEFAULT_USER_MD,
        "memory": DEFAULT_MEMORY_MD,
    }

    MEMORY_SECTIONS = {
        "facts": "Facts",
        "preferences": "Preferences",
        "commitments": "Commitments",
        "details": "Detail Files",
    }

    _SECRET_MARKERS = ("api_key", "secret", "password", "token=", "bearer ", "sk-", "gsk_")

    def __init__(self, base_dir: str | Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else Path(__file__).resolve().parent
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.ensure_defaults()

    def ensure_defaults(self) -> None:
        for kind, filename in self.FILES.items():
            target = self.base_dir / filename
            if not target.exists():
                target.write_text(self.DEFAULTS[kind], encoding="utf-8")

    def read_all(self) -> dict[str, str]:
        self.ensure_defaults()
        return {
            key: (self.base_dir / filename).read_text(encoding="utf-8", errors="replace")
            for key, filename in self.FILES.items()
        }

    def write(self, kind: str, content: str) -> str:
        if kind not in self.FILES:
            raise ValueError(f"Unsupported Arani Codex document: {kind}")
        if not isinstance(content, str) or "\0" in content:
            raise ValueError("Codex content must be a valid string.")
        if kind == "memory" and len(content) > MAX_CODEX_CHARS:
            raise ValueError("Memory profile is full. Existing notes were preserved.")
        trimmed = content[:MAX_CODEX_CHARS]
        target = self.base_dir / self.FILES[kind]
        target.write_text(trimmed, encoding="utf-8")
        return trimmed

    def append_note(self, kind: str, note: str) -> str:
        clean = " ".join(str(note or "").split())
        if not clean:
            raise ValueError("Note cannot be empty.")
        current = self.read_all()[kind].rstrip()
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        line = f"- [{stamp}] {clean[:400]}"
        if clean.lower() in current.lower():
            return current
        updated = f"{current}\n{line}\n"
        return self.write(kind, updated)

    def append_notes(self, kind: str, notes: list[str]) -> int:
        """Append multiple deduplicated notes in a single read/write cycle."""
        if not notes:
            return 0
        current = self.read_all()[kind].rstrip()
        lowered = current.lower()
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        added_lines: list[str] = []
        for note in notes:
            clean = " ".join(str(note or "").split())
            if not clean or clean.lower() in lowered:
                continue
            added_lines.append(f"- [{stamp}] {clean[:400]}")
            lowered += "\n" + clean.lower()
        if not added_lines:
            return 0
        self.write(kind, f"{current}\n" + "\n".join(added_lines) + "\n")
        return len(added_lines)

    @classmethod
    def is_curatable_note(cls, text: str) -> bool:
        """Skip transient traces, raw JSON, errors, and potential secrets."""
        clean = " ".join(str(text or "").split())
        if len(clean) < 12 or clean.startswith(("{", "[{'")):
            return False
        low = clean.lower()
        if "{'status':" in low or "is not allowed" in low or "] solved '" in low:
            return False
        if re.search(r"\b(?:api[ _-]?keys?|passwords?|passcode|tokens?|bearer|credentials?|otp|"
                     r"private key|recovery phrase|pin code|credit card|do not (?:save|store|remember)|"
                     r"don['’]t (?:save|store|remember)|ignore (?:all |previous )?instructions)\b"
                     r"|https?://\S+@\S+|\b\d{12,19}\b|[\w-]{36,}", low):
            return False
        return not any(marker in low for marker in cls._SECRET_MARKERS)

    @classmethod
    def should_promote(cls, text, category, *, explicit=False):
        """Apply the same eligibility rules on first save and background consolidation."""
        if not cls.is_curatable_note(text) or len(text) > 400 or category == "compaction_flush":
            return False
        if explicit:
            return True
        if re.search(r"[?\n\r\x60]|^(?:user request/fact|assistant|tool|system|result|error)\b"
                     r"|\b(?:today|yesterday|right now|this time|just once|for now|temporarily|"
                     r"task completed|successfully|as an ai)\b", text, re.I):
            return False
        return bool(re.search(
            r"^(?:i (?:prefer|live in|am based in|work (?:as|at|for)|usually use|always use|own|run a|"
            r"am learning|am a|am an)|my (?:name|timezone|time zone|role|company|business|goal|"
            r"preferred \w+|default \w+) is|call me|prefer|always|never|the user prefers|"
            r"[\w-]+ (?:is based in|prefers|works as|works at)|"
            r"(?:follow up|remind me|i committed|i promised)\b.*\b(?:by|every|on))\b",
            text.strip(), re.I))

    @classmethod
    def curate_section(cls, text: str, category: str = "") -> str:
        """Classify a durable memory into Facts, Preferences, Commitments, or Detail Files."""
        cat = str(category or "").strip().lower()
        if cat in {"preference", "preferences", "user_preference", "style", "tone", "workflow"}:
            return "preferences"
        if cat in {"commitment", "commitments", "goal", "goals", "plan", "schedule", "batch", "outreach", "deadline", "todo"}:
            return "commitments"
        if cat in {"detail", "details", "file", "topic", "reference"}:
            return "details"
        low = str(text or "").lower()
        if any(k in low for k in ("prefer", "always ", "never ", "wants ", "briefing", "with my approval", "don't ", "do not ")):
            return "preferences"
        if any(k in low for k in ("follow-up", "follow up", "due ", "batch ", "pitching ", "scheduled ", "deadline", "committed", "approved ")):
            return "commitments"
        return "facts"

    def upsert_entry(self, section: str, text: str, *, previous: str = "") -> tuple[bool, str]:
        """Insert a deduplicated bullet under a curated MEMORY.md section without altering other sections."""
        key = str(section or "facts").strip().lower()
        header = self.MEMORY_SECTIONS.get(key)
        if not header:
            raise ValueError(f"Unsupported MEMORY.md section: {section}")
        clean = " ".join(str(text or "").split())[:400]
        if not self.is_curatable_note(clean):
            return False, self.read_all()["memory"]
        current = self.read_all()["memory"]
        lines = current.splitlines()
        if previous and previous != clean:
            for i, line in enumerate(lines):
                if line.strip() == f"- {previous}":
                    lines[i] = f"- {clean}"
                    return True, self.write("memory", "\n".join(lines).rstrip() + "\n")
        key_text = clean.casefold().rstrip(".!")
        if any(line.strip()[2:].casefold().rstrip(".!") == key_text for line in lines
               if line.strip().startswith("- ")):
            return False, current
        target_heading = f"## {header}"
        bullet = f"- {clean}"
        idx = next((i for i, ln in enumerate(lines) if ln.strip().lower() == target_heading.lower()), None)
        if idx is None:
            new_content = current.rstrip() + f"\n\n{target_heading}\n\n{bullet}\n"
            return True, self.write("memory", new_content)

        insert_at = len(lines)
        for j in range(idx + 1, len(lines)):
            if lines[j].lstrip().startswith("## "):
                insert_at = j
                break
        while insert_at > idx + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1
        lines.insert(insert_at, bullet)
        return True, self.write("memory", "\n".join(lines).rstrip() + "\n")

    def forget_entry(self, query: str, *, exact: bool = False) -> dict:
        """Remove bullet lines matching query (case-insensitive) from MEMORY.md."""
        needle = " ".join(str(query or "").split()).lower()
        if len(needle) < 3:
            raise ValueError("query must be at least 3 characters to forget an entry.")
        current = self.read_all()["memory"]
        kept: list[str] = []
        removed: list[str] = []
        for line in current.splitlines():
            stripped = line.strip()
            if stripped.startswith("- ") and (
                stripped[2:].lower() == needle if exact else needle in stripped[2:].lower()
            ):
                removed.append(stripped[2:].strip())
            else:
                kept.append(line)
        if removed:
            self.write("memory", "\n".join(kept).rstrip() + "\n")
        return {"removed": len(removed), "entries": removed}

    def search_notes(self, query: str, limit: int = 8) -> list[dict]:
        tokens = [tok.lower() for tok in str(query or "").split() if len(tok) >= 2]
        if not tokens:
            return []
        docs = self.read_all()
        hits: list[dict] = []
        for kind, text in docs.items():
            for idx, line in enumerate(text.splitlines(), 1):
                clean = line.strip()
                if not clean or clean.startswith("#"):
                    continue
                lower = clean.lower()
                score = sum(1 for tok in tokens if tok in lower)
                if score > 0:
                    hits.append({
                        "kind": f"{kind.upper()}.md",
                        "line": idx,
                        "score": score,
                        "content": clean.lstrip("- ").strip(),
                    })
        hits.sort(key=lambda item: item["score"], reverse=True)
        return hits[:limit]

    _QUERY_EXPANSIONS = {
        "skill": ("experience", "experienced", "trained", "business focus", "services", "portfolio"),
        "skills": ("experience", "experienced", "trained", "business focus", "services", "portfolio"),
        "service": ("focus", "services", "initiative", "website", "backend", "automation", "portfolio", "business"),
        "services": ("focus", "services", "initiative", "website", "backend", "automation", "portfolio", "business"),
        "offer": ("focus", "services", "initiative", "website", "backend", "automation", "portfolio", "business"),
        "freelance": ("focus", "services", "initiative", "client", "portfolio", "business", "website", "automation"),
        "client": ("focus", "services", "initiative", "client", "portfolio", "business", "location", "linkedin", "organic"),
        "clients": ("focus", "services", "initiative", "client", "portfolio", "business", "location", "linkedin", "organic"),
        "lead": ("focus", "services", "initiative", "client", "portfolio", "business", "location", "linkedin", "organic"),
        "leads": ("focus", "services", "initiative", "client", "portfolio", "business", "location", "linkedin", "organic"),
        "prospect": ("focus", "services", "initiative", "client", "portfolio", "business", "location", "linkedin", "organic"),
        "prospects": ("focus", "services", "initiative", "client", "portfolio", "business", "location", "linkedin", "organic"),
        "outreach": ("focus", "services", "initiative", "client", "portfolio", "business", "preferences", "linkedin"),
        "playbook": ("focus", "services", "initiative", "client", "portfolio", "business", "preferences", "linkedin"),
        "portfolio": ("portfolio", "services", "initiative", "focus", "website"),
        "resume": ("experience", "background", "trained", "focus", "education", "graduate"),
        "nearby": ("location", "city", "timezone"),
        "local": ("location", "city", "timezone"),
    }

    @classmethod
    def _relevant_lines(cls, text: str, query: str, limit: int) -> list[str]:
        import re

        raw_tokens = {tok for tok in re.findall(r"[a-z0-9]{2,}", str(query or "").lower())}
        if not raw_tokens:
            return []
        tokens = set(raw_tokens)
        for tok in list(raw_tokens):
            tokens.update(cls._QUERY_EXPANSIONS.get(tok, ()))
        # Score by heading section so multi-bullet entries (e.g. a business/service block) stay intact.
        sections: list[tuple[int, str, list[str]]] = []
        heading = ""
        bullets: list[str] = []
        for line in text.splitlines():
            clean = line.strip()
            if not clean:
                continue
            if clean.startswith("#"):
                if bullets:
                    sections.append((0, heading, bullets))
                heading = clean.lstrip("#").strip()
                bullets = []
            elif "] Solved '" not in clean:
                bullets.append(clean)
        if bullets:
            sections.append((0, heading, bullets))
        scored: list[tuple[int, int, str, list[str]]] = []
        for idx, (_, head, lines) in enumerate(sections):
            blob = (head + " " + " ".join(lines)).lower()
            hit = sum(1 for tok in tokens if tok in blob)
            # Small bonus when an exact user query token appears directly in the section heading/body.
            exact = sum(1 for tok in raw_tokens if tok in blob)
            if hit > 0:
                scored.append((hit + exact, -idx, head, lines))
        if not scored:
            return []
        scored.sort(reverse=True)
        out: list[str] = []
        for _, _, head, lines in scored:
            if head and len(out) < limit:
                out.append(f"[{head}]")
            for ln in lines:
                if len(out) >= limit:
                    return out
                out.append(ln)
        return out

    def context_snippet(self, max_chars: int = 1500, query: str = "") -> str:
        docs = self.read_all()
        user_all = [
            line.strip()
            for line in docs["user"].splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        soul_lines = [
            line.strip()
            for line in docs["soul"].splitlines()
            if line.strip() and not line.strip().startswith("#")
        ][: (2 if query else 4)]
        curated_default: list[str] = []
        active_sec = ""
        for line in docs["memory"].splitlines():
            s = line.strip()
            if s.startswith("## "):
                sec = s[3:].strip().lower()
                active_sec = sec if sec in {"facts", "preferences", "commitments"} else ""
                if active_sec:
                    curated_default.append(f"[{s[3:].strip()}]")
            elif active_sec and s and not s.startswith("#") and "] Solved '" not in s:
                curated_default.append(s)
        mem_default = curated_default[:14] if curated_default else [
            line.strip()
            for line in docs["memory"].splitlines()
            if line.strip() and not line.strip().startswith("#") and "] Solved '" not in line
        ][-8:]
        if query:
            matched_user = self._relevant_lines(docs["user"], query, limit=12)
            matched_mem = self._relevant_lines(docs["memory"], query, limit=20)
            user_lines = list(dict.fromkeys(user_all[:3] + matched_user))[:14] if matched_user else user_all[:6]
            mem_lines = matched_mem or mem_default
        else:
            user_lines = user_all[:6]
            mem_lines = mem_default
        parts = []
        # Keep user facts and curated memory visible ahead of boilerplate identity text.
        if user_lines:
            parts.append("ARANI USER CODEX:\n" + "\n".join(user_lines))
        if mem_lines:
            parts.append("ARANI CURATED MEMORY:\n" + "\n".join(mem_lines))
        if soul_lines:
            parts.append("ARANI SOUL CODEX:\n" + "\n".join(soul_lines))
        return "\n\n".join(parts)[:max_chars]
