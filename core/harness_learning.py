"""Harness2-inspired recursive agent harnessing and experience library for Arani.

Implements the two-level recursion pattern from google-research/harness2:
1. Task-level recursion (`propose_probe_compose`): Propose candidate harness
   overlays, probe them on the task, and compose the strongest variant from
   execution evidence without requiring ground-truth verifiers.
2. Harnessing-level recursion (`ExperienceLibrary` + `ExperienceReflector`):
   Reflect on completed task executions and persist domain-scoped,
   evidence-backed lessons (`cue`, `lesson`, `evidence`, `confidence`) as
   human-readable markdown under `data/harness_library/<domain>/`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable, Sequence


_VALID_CONFIDENCE = {"high", "medium", "low"}
_CONFIDENCE_RANK = {"high": 3, "medium": 2, "low": 1}
_STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "to", "of", "in", "on", "at",
    "is", "are", "was", "were", "be", "with", "from", "by", "this", "that",
    "can", "you", "please", "how", "what", "when", "where", "why",
}


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", str(value or "").strip()).strip("-._")
    return cleaned[:80] or "task"


def _domain_dir(domain: str) -> str:
    cleaned = re.sub(r"\s*[/\\]\s*", "__", str(domain or "").strip())
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", cleaned).strip("-._")
    return cleaned.lower() or "general"


def _tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-zA-Z0-9_]+", str(text or "").lower())
        if len(tok) > 2 and tok not in _STOPWORDS
    }


def has_experience(experience: dict[str, Any] | None) -> bool:
    """Return True when cue, lesson, and evidence are all non-empty strings."""
    return isinstance(experience, dict) and all(
        isinstance(experience.get(key), str) and experience[key].strip()
        for key in ("cue", "lesson", "evidence")
    )


def _extract_field(text: str, name: str) -> str:
    prefix = f"- **{name}**:"
    for line in text.splitlines():
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return ""


def _recovery_tools(name):
    return {
        "slide_plan": {"create_pptx_presentation"},
        "content_review": {"create_pptx_presentation", "create_docx_document"},
        "python_draft": {"run_pytest"},
    }.get(name, {name})


class ExperienceLibrary:
    """Domain-scoped markdown library of transferable lessons (`INDEX.md` + `entries/*.md`)."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def domain_path(self, domain: str) -> Path:
        return self.root / _domain_dir(domain)

    def track_outcomes(self, domain, calls, status):
        """Count one observation per tool per task. Never persist arguments or prompts."""
        import sqlite3
        from contextlib import closing
        domain = _domain_dir(domain)
        observed = {}
        last_success = {}
        last_failure = {}
        for index, call in enumerate(calls):
            if not isinstance(call, dict) or call.get("status") not in {"success", "failed"}:
                continue
            tool = str(call.get("tool", ""))
            if re.fullmatch(r"[a-z][a-z0-9_]{1,60}", tool):
                observed.setdefault(tool, []).append(call["status"])
                if call["status"] == "success":
                    last_success[tool] = index
                else:
                    last_failure[tool] = index
        if not observed:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.root / "outcomes.db")) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS outcomes(
                domain TEXT, tool TEXT, runs INTEGER, failures INTEGER, repairs INTEGER,
                PRIMARY KEY(domain,tool))""")
            for tool, attempts in observed.items():
                failed = int("failed" in attempts)
                recovered = int(failed and status == "completed" and any(
                    last_success.get(check, -1) > max(last_failure[tool], last_failure.get(check, -1))
                    for check in _recovery_tools(tool)))
                db.execute("""INSERT INTO outcomes VALUES (?, ?, 1, ?, ?)
                    ON CONFLICT(domain,tool) DO UPDATE SET runs=runs+1,
                    failures=failures+excluded.failures, repairs=repairs+excluded.repairs""",
                    (domain, tool, failed, recovered))

    def outcomes(self, *, include_successes=False):
        try:
            rows = self._read_outcomes()
            return rows if include_successes else [r for r in rows if r["failures"]]
        except (OSError, sqlite3.Error):
            return []

    def _read_outcomes(self):
        from contextlib import closing
        path = self.root / "outcomes.db"
        if not path.exists():
            return []
        with closing(sqlite3.connect(path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(
                "SELECT * FROM outcomes ORDER BY failures-repairs DESC, domain, tool")]

    def entry_path(self, domain: str, task_id: str) -> Path:
        return self.domain_path(domain) / "entries" / f"{_slug(task_id)}.md"

    def record_experience(
        self,
        domain: str,
        task_id: str,
        *,
        cue: str,
        lesson: str,
        evidence: str,
        confidence: str = "medium",
        why: str = "",
        adopted_label: str = "",
    ) -> Path | None:
        """Persist one evidence-backed lesson and rebuild that domain's INDEX.md."""
        exp = {"cue": cue, "lesson": lesson, "evidence": evidence}
        if not has_experience(exp):
            return None

        norm_conf = confidence.strip().lower() if isinstance(confidence, str) else "medium"
        if norm_conf not in _VALID_CONFIDENCE:
            norm_conf = "medium"

        dom_name = _domain_dir(domain)
        path = self.entry_path(dom_name, task_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        lines = [
            f"# {task_id}",
            "",
            f"- **domain**: {dom_name}",
            f"- **updated_at**: {stamp}",
        ]
        if adopted_label:
            lines.append(f"- **adopted**: {adopted_label.strip()}")
        lines.extend([
            "",
            "## Transferable lesson",
            f"- **cue**: {cue.strip()}",
            f"- **lesson**: {lesson.strip()}",
            f"- **evidence**: {evidence.strip()}",
            f"- **confidence**: {norm_conf}",
            "",
        ])
        if why.strip():
            lines.extend(["## Why this was chosen", why.strip(), ""])

        if path.is_file():
            previous = path.read_text(encoding="utf-8", errors="replace")
            if _extract_field(previous, "lesson") == lesson.strip():
                for key in ("wins", "losses"):
                    value = _extract_field(previous, key)
                    if value and value.isdigit():
                        lines.append(f"- **{key}**: {value}")
        path.write_text("\n".join(lines), encoding="utf-8")
        self.rebuild_index(dom_name)
        return path

    def rebuild_index(self, domain: str) -> Path:
        """Regenerate `<domain>/INDEX.md` from the entry files on disk."""
        dom_path = self.domain_path(domain)
        entries_dir = dom_path / "entries"
        files = sorted(entries_dir.glob("*.md")) if entries_dir.is_dir() else []

        rows = [
            f"# Harness Library — {_domain_dir(domain)}",
            "",
            "Evidence-backed transferable lessons learned from past Arani interactions.",
            "",
        ]
        if not files:
            rows.append("_(empty)_")
        for f in files:
            content = f.read_text(encoding="utf-8", errors="replace")
            cue = _extract_field(content, "cue")
            lesson = _extract_field(content, "lesson")
            conf = _extract_field(content, "confidence") or "medium"
            rows.extend([
                f"## `entries/{f.name}`",
                f"- **confidence**: {conf}",
                f"- **cue**: {cue}",
                f"- **lesson**: {lesson}",
                "",
            ])

        dom_path.mkdir(parents=True, exist_ok=True)
        index_path = dom_path / "INDEX.md"
        index_path.write_text("\n".join(rows), encoding="utf-8")
        return index_path

    def list_entries(self, domain: str | None = None) -> list[dict[str, str]]:
        """List stored experience entries across one or all domains."""
        if not self.root.is_dir():
            return []
        dom_dirs = (
            [self.domain_path(domain)]
            if domain
            else sorted(p for p in self.root.iterdir() if p.is_dir())
        )
        items: list[dict[str, str]] = []
        for d in dom_dirs:
            entries_dir = d / "entries"
            if not entries_dir.is_dir():
                continue
            for f in sorted(entries_dir.glob("*.md")):
                text = f.read_text(encoding="utf-8", errors="replace")
                items.append({
                    "domain": d.name,
                    "task_id": f.stem,
                    "cue": _extract_field(text, "cue"),
                    "lesson": _extract_field(text, "lesson"),
                    "evidence": _extract_field(text, "evidence"),
                    "confidence": _extract_field(text, "confidence") or "medium",
                    "updated_at": _extract_field(text, "updated_at"),
                    "wins": _extract_field(text, "wins") or "0",
                    "losses": _extract_field(text, "losses") or "0",
                })
        return items

    def recall_request(self, text: str) -> dict | None:
        """Resolve explicit local recall before ordinary chat or task routing."""
        if re.fullmatch(
            r"(?:what (?:lessons? )?(?:did (?:you|arani) learn|have you (?:learned|learnt)|you learned)"
            r"|(?:do you remember|recall|show me) (?:the |your )?(?:harness2? )?lessons?"
            r"|did you (?:not )?learn (?:any )?lessons?|(?:show|list|recall) (?:me )?(?:your |the )?(?:harness2? )?lessons?"
            r"|i meant (?:from )?(?:the )?harness2?|/harness)"
            r"(?: (?:from (?:the )?harness2?|so far|earlier|before|(?:in|from) (?:our |the )?(?:last|previous|earlier) sessions?))*[?.!]*",
            text.strip(), re.I):
            return {"intent": "QUESTION", "status": "completed",
                    "source_label": "Harness2 memory", "answer": self.describe_lessons()}
        return None

    def describe_lessons(self, limit: int = 12) -> str:
        """Read the durable entries again, including updates from another session."""
        entries = sorted(self.list_entries(), key=lambda row: row["updated_at"], reverse=True)
        if not entries:
            return "No saved Harness2 lessons were found in this Arani installation."
        lines = [f"Harness2 has {len(entries)} saved lesson(s) across sessions."]
        for entry in entries[:limit]:
            lines.append(f"- {entry['domain']} ({entry['confidence']}) — {entry['lesson'][:400]}")
        if len(entries) > limit:
            lines.append("Use /harness in the local CLI for the full list.")
        return "\n".join(lines)

    def forget(self, domain: str, task_id: str) -> bool:
        """Delete a stored experience entry and rebuild the domain index."""
        path = self.entry_path(domain, task_id)
        if not path.is_file():
            return False
        path.unlink()
        self.rebuild_index(domain)
        return True

    def evaluate_lesson(self, domain: str, task_id: str, succeeded: bool) -> dict[str, Any]:
        """Record a lesson's live outcome and retire lessons that repeatedly fail without wins."""
        path = self.entry_path(domain, task_id)
        if not path.is_file():
            return {"status": "missing"}
        raw = path.read_text(encoding="utf-8", errors="replace")
        wins = int(_extract_field(raw, "wins") or 0) + (1 if succeeded else 0)
        losses = int(_extract_field(raw, "losses") or 0) + (0 if succeeded else 1)
        if losses >= 2 and wins == 0:
            self.forget(domain, task_id)
            return {"status": "retired", "wins": wins, "losses": losses}
        updated = re.sub(r"^-\s*\*\*(?:wins|losses)\*\*:.*\n?", "", raw, flags=re.M).rstrip()
        updated += f"\n- **wins**: {wins}\n- **losses**: {losses}\n"
        path.write_text(updated, encoding="utf-8")
        return {"status": "promoted" if wins >= 2 and wins > losses else "active", "wins": wins, "losses": losses}

    def promote_to_skill(
        self,
        domain: str,
        task_id: str,
        skills_root: str | Path,
        *,
        skill_name: str | None = None,
    ) -> Path:
        """Graduate a learned ExperienceLibrary entry into a reusable SKILL.md playbook."""
        entry_file = self.entry_path(domain, task_id)
        if not entry_file.is_file():
            raise FileNotFoundError(f"Experience entry not found: {domain}/{task_id}")
        raw = entry_file.read_text(encoding="utf-8", errors="replace")
        cue = _extract_field(raw, "cue")
        lesson = _extract_field(raw, "lesson")
        evidence = _extract_field(raw, "evidence")
        confidence = _extract_field(raw, "confidence") or "medium"
        if not (cue and lesson and evidence):
            raise ValueError("Experience entry is incomplete and cannot be promoted.")

        name = _slug(skill_name or f"{_domain_dir(domain)}-{task_id}")
        skill_dir = Path(skills_root) / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text(
            "\n".join([
                "---",
                f"name: {name}",
                f"description: Learned {domain} guidance when {cue[:120]}",
                f"source: harness_library/{_domain_dir(domain)}/{task_id}",
                f"confidence: {confidence}",
                "---",
                "",
                f"# {name}",
                "",
                "## When to use",
                f"- {cue}",
                "",
                "## Guidance",
                f"- {lesson}",
                "",
                "## Evidence",
                f"- {evidence}",
                "",
            ]),
            encoding="utf-8",
        )
        return skill_md

    def retrieve_guidance(
        self,
        *,
        domain: str | None = None,
        query: str = "",
        limit: int = 3,
        max_chars: int = 600,
        selected: list | None = None,
    ) -> str:
        """Return compact bullet guidance ranked by query/cue overlap and confidence."""
        entries = self.list_entries(domain=domain)
        if not entries and domain:
            entries = self.list_entries(domain=None)
        if not entries:
            return ""

        q_tokens = _tokens(query)
        scored: list[tuple[tuple[int, int, str], dict[str, str]]] = []
        recurring = {(row["domain"], "repair-" + row["tool"]) for row in self.outcomes()
                     if row["failures"] - row["repairs"] >= 2}
        for entry in entries:
            entry_tokens = _tokens(f"{entry['domain']} {entry['cue']} {entry['lesson']}")
            overlap = len(q_tokens & entry_tokens) if q_tokens else 0
            # A weak same-domain match must not keep injecting losing advice.
            if overlap == 0 and str(entry.get("losses", "")).isdigit() and int(entry["losses"]) > 0:
                continue
            if q_tokens and overlap == 0 and (not domain or entry["domain"] != _domain_dir(domain)):
                continue
            conf_rank = _CONFIDENCE_RANK.get(entry["confidence"], 2)
            try:
                net_wins = int(entry.get("wins", 0)) - int(entry.get("losses", 0))
            except (TypeError, ValueError):
                net_wins = 0
            if net_wins <= -2:
                continue
            conf_rank += max(-2, min(2, net_wins))
            if (entry["domain"], entry["task_id"]) in recurring:
                conf_rank += 3
            scored.append(((overlap, conf_rank, entry["updated_at"]), entry))

        scored.sort(key=lambda item: item[0], reverse=True)
        chosen = [item[1] for item in scored[: max(1, limit)]]
        lines = []
        for e in chosen:
            lines.append(f"- [{e['domain']}] When {e['cue']}: {e['lesson']} (evidence: {e['evidence']})")
            if selected is not None:
                selected.append((e["domain"], e["task_id"], len("\n".join(lines))))
        text = "\n".join(lines)
        return text[:max_chars] if max_chars and len(text) > max_chars else text


def infer_domain(task_text: str, raw_result: dict[str, Any] | None = None) -> str:
    plan = raw_result.get("plan") if isinstance(raw_result, dict) else None
    steps = plan.get("steps", []) if isinstance(plan, dict) else []
    actions = {str(s.get("action", "")).strip().lower() for s in steps if isinstance(s, dict)}
    lower = str(task_text or "").lower()
    if re.search(r"\b(?:powerpoint|pptx?|docx|presentation|slides?)\b", lower):
        return "writing"
    if re.search(r"\b(?:plugins?|registry)\b", lower):
        return "plugins"
    if actions & {"research", "web_search"} or any(k in lower for k in ("search", "research", "web", "url")):
        return "research"
    if actions & {"implementation", "test", "code"} or any(k in lower for k in ("test", "bug", "code", "pytest", "refactor", "fix")):
        return "coding"
    if actions & {"analyze_data"} or any(k in lower for k in ("csv", "data", "chart", "sql", "analy")):
        return "data"
    if actions & {"write", "writer"} or any(k in lower for k in ("doc", "report", "pptx", "slide", "write")):
        return "writing"
    return "general"


class ExperienceReflector:
    """Harnessing-level reflector: distills execution evidence into ExperienceLibrary entries."""

    def __init__(
        self,
        library: ExperienceLibrary,
        llm: Any = None,
        llm_factory: Callable[[], Any] | None = None,
    ):
        self.library = library
        self.llm = llm
        self._llm_factory = llm_factory

    def reflect_and_record(
        self,
        task_text: str,
        raw_result: Any,
        *,
        task_id: str | None = None,
    ) -> dict[str, str] | None:
        """Extract a transferable lesson from execution evidence and persist it if valid."""
        if not isinstance(raw_result, dict):
            return None

        status = str(raw_result.get("status", "")).strip().lower()
        if status not in {"completed", "partial", "failed", "needs_review", "incomplete", "planning_failed"}:
            return None

        from core.verification import result_problem
        if status == "completed" and result_problem(raw_result):
            status = "needs_review"
        domain = infer_domain(task_text, raw_result)
        try:
            self.library.track_outcomes(domain, raw_result.get("tool_calls") or [], status)
        except (OSError, sqlite3.Error):
            pass  # Optional telemetry cannot invalidate task output.
        from hashlib import sha256
        tid = task_id or f"{domain}_{sha256(task_text.encode()).hexdigest()[:16]}"

        extracted = self._tool_lesson(raw_result, domain, status)
        if extracted:
            # One entry per observed failure pattern, without storing the user's prompt.
            tid = "repair-" + extracted.pop("pattern")
        elif raw_result.get("agent") == "PiAgentRuntime":
            return None
        else:
            llm = self.llm
            if llm is None and self._llm_factory is not None:
                try:
                    llm = self._llm_factory()
                except Exception:
                    llm = None
            extracted = self._reflect_with_llm(task_text, raw_result, domain, llm) if llm is not None else None
        if not has_experience(extracted):
            extracted = self._reflect_deterministic(task_text, raw_result, domain, status)

        if not has_experience(extracted):
            return None

        saved = self.library.record_experience(
            extracted.get("domain", domain),
            tid,
            cue=extracted["cue"],
            lesson=extracted["lesson"],
            evidence=extracted["evidence"],
            confidence=extracted.get("confidence", "medium"),
            why=extracted.get("why", ""),
        )
        if saved is None:
            return None
        return {
            "domain": _domain_dir(extracted.get("domain", domain)),
            "task_id": tid,
            "cue": extracted["cue"],
            "lesson": extracted["lesson"],
            "evidence": extracted["evidence"],
            "confidence": extracted.get("confidence", "medium"),
            "path": str(saved),
        }

    @staticmethod
    def _tool_lesson(result, domain, status):
        calls = [c for c in result.get("tool_calls") or [] if isinstance(c, dict)]
        repairs = {
            "slide_plan": ("PowerPoint slides",
                           "Plain lines only. Cover: Topic | Goal. Then: Action | Reason | Example. Count cover as one slide."),
            "python_draft": ("Python function drafts rejected before pytest",
                             "Provide a complete function and direct assertion tests. Avoid imports and markdown instructions."),
            "run_pytest": ("Python tests failed during implementation",
                           "Check boundary cases and rerun pytest after repairing the implementation."),
        }
        for i, call in enumerate(calls):
            name = str(call.get("tool", ""))
            if call.get("status") != "failed" or not re.fullmatch(r"[a-z][a-z0-9_]{1,60}", name):
                continue
            check = next((c.get("tool") for c in reversed(calls[i+1:])
                          if c.get("tool") in _recovery_tools(name) and c.get("status") == "success"), None)
            recovered = status == "completed" and check is not None
            cue, lesson = repairs.get(name, (
                f"{domain} tasks using {name}",
                f"Check the input schema and prerequisites of {name} before calling it. Verify its output before reporting success."))
            return {"pattern": name, "domain": domain, "cue": cue, "lesson": lesson,
                    "evidence": f"{name} failed. " + (f"{check} subsequently succeeded." if recovered else "Recovery unverified."),
                    "confidence": "high" if recovered else "medium"}
        return None

    def _reflect_with_llm(
        self,
        task_text: str,
        raw_result: dict[str, Any],
        domain: str,
        llm: Any,
    ) -> dict[str, Any] | None:
        summary = raw_result.get("summary") or {}
        verification = raw_result.get("verification") or {}
        prompt = (
            "Reflect on this agent task execution and extract ONE general, reusable harness lesson.\n"
            "Return ONLY JSON with keys: domain, cue, lesson, evidence, confidence (high|medium|low).\n"
            "Do NOT include private user data; focus on tool/workflow behavior.\n"
            f"Domain hint: {domain}\n"
            f"Status: {raw_result.get('status')}\n"
            f"Summary: {json.dumps(summary, default=str)[:400]}\n"
            f"Verification: {json.dumps(verification, default=str)[:400]}\n"
        )
        try:
            reply = llm.chat(
                messages=[{"role": "user", "content": prompt}],
                system_prompt="You are a concise Harness2 Experience Reflector. Output valid JSON only.",
                max_tokens=220,
            )
            match = re.search(r"\{.*\}", str(reply or ""), re.DOTALL)
            if not match:
                return None
            parsed = json.loads(match.group(0))
            if not has_experience(parsed):
                return None
            parsed["domain"] = domain
            parsed["evidence"] = (f"status={raw_result.get('status')}, "
                                  f"steps={summary.get('completed_steps', 0)}/{summary.get('total_steps', 0)}, "
                                  f"failed={summary.get('failed_steps', 0)}")
            if raw_result.get("status") != "completed" or not verification:
                parsed["confidence"] = "medium"
            return parsed
        except Exception:
            return None

    def _reflect_deterministic(
        self,
        task_text: str,
        raw_result: dict[str, Any],
        domain: str,
        status: str,
    ) -> dict[str, str] | None:
        summary = raw_result.get("summary") if isinstance(raw_result.get("summary"), dict) else {}
        verification = raw_result.get("verification") if isinstance(raw_result.get("verification"), dict) else {}
        records = verification.get("records", []) if isinstance(verification.get("records"), list) else []
        completed = int(summary.get("completed_steps", 0) or 0)
        total = int(summary.get("total_steps", 0) or 0)
        failed = int(summary.get("failed_steps", 0) or 0)

        failed_actions = [
            str(r.get("action", "")).strip()
            for r in records
            if isinstance(r, dict) and r.get("status") in {"failed", "needs_review"} and r.get("action")
        ]
        if failed_actions:
            action_list = ", ".join(dict.fromkeys(failed_actions))
            return {
                "domain": domain,
                "cue": f"running {domain} tasks involving {action_list}",
                "lesson": f"Verify {action_list} outputs explicitly with readback or targeted checks before finishing.",
                "evidence": f"status={status}; flagged actions={action_list}; steps={completed}/{total}",
                "confidence": "medium",
            }

        if status == "completed" and total >= 2 and completed == total and failed == 0:
            actions = [
                str(s.get("action", "")).strip()
                for s in (raw_result.get("plan") or {}).get("steps", [])
                if isinstance(s, dict) and s.get("action")
            ]
            if not actions:
                return None
            pipeline = " -> ".join(actions[:4])
            return {
                "domain": domain,
                "cue": f"executing multi-step {domain} workflows",
                "lesson": f"Follow the verified step sequence ({pipeline}) and confirm each step before proceeding.",
                "evidence": f"status=completed; {completed}/{total} steps passed with 0 failures",
                "confidence": "high" if records else "medium",
            }
        return None


@dataclass
class ProbeOutcome:
    label: str
    guidance: str
    score: float
    status: str
    evidence: str


def _score_probe_result(raw_result: Any) -> tuple[float, str, str]:
    if not isinstance(raw_result, dict):
        text = str(raw_result or "").strip()
        return (1.0 if text else 0.0, "completed" if text else "failed", f"text_len={len(text)}")

    status = str(raw_result.get("status", "completed")).strip().lower()
    from core.verification import result_problem
    if status == "completed" and result_problem(raw_result):
        status = "needs_review"
    summary = raw_result.get("summary") if isinstance(raw_result.get("summary"), dict) else {}
    completed = int(summary.get("completed_steps", 0) or 0)
    failed = int(summary.get("failed_steps", 0) or 0)
    answer = str(raw_result.get("answer", "") or "").strip()

    score = 0.0
    if status == "completed":
        score += 3.0
    elif status == "partial":
        score += 1.5
    score += completed * 0.5
    score -= failed * 1.0
    if answer:
        score += 0.5
    evidence = f"status={status}, completed={completed}, failed={failed}, answer_len={len(answer)}"
    return score, status, evidence


def propose_probe_compose(
    task_text: str,
    probe_fn: Callable[[str, str], dict[str, Any]],
    *,
    candidates: Sequence[tuple[str, str]] | None = None,
    library: ExperienceLibrary | None = None,
    domain: str = "general",
    k: int = 2,
) -> dict[str, Any]:
    """Task-level Propose-Probe-Compose recursion (Harness2 pattern).

    1. Propose: Build up to `k` candidate guidance overlays (plus prior library guidance).
    2. Probe: Execute `probe_fn(task_text, guidance)` on each candidate and score execution evidence.
    3. Compose: Adopt the highest-scoring variant and optionally persist its lesson.
    """
    prior = library.retrieve_guidance(domain=domain, query=task_text, limit=2) if library and candidates is None else ""
    if candidates is None:
        pool: list[tuple[str, str]] = [
            ("inv1", "Verify inputs, inspect existing state first, and confirm outputs with concrete evidence."),
            ("dom1", f"Focus on {domain} best practices; keep steps minimal and cite observed tool outputs."),
        ]
        if prior:
            pool[0] = ("inv1", f"{pool[0][1]}\n{prior}")
        proposals = pool[: max(1, k)]
    else:
        proposals = list(candidates)[: max(1, k)]

    outcomes: list[ProbeOutcome] = []
    for label, guidance in proposals:
        res = probe_fn(task_text, guidance)
        score, status, evidence = _score_probe_result(res)
        outcomes.append(
            ProbeOutcome(
                label=label,
                guidance=guidance,
                score=score,
                status=status,
                evidence=evidence,
            )
        )

    winner = max(outcomes, key=lambda o: (o.status == "completed", o.score))
    composed = winner.guidance
    adopted_path: str | None = None
    if library is not None and winner.status == "completed" and winner.score >= 3.0:
        saved = library.record_experience(
            domain,
            f"ppc_{_slug(task_text[:36])}",
            cue=f"{domain} tasks similar to: {task_text[:80]}",
            lesson=composed.splitlines()[0],
            evidence=f"{winner.label}: {winner.evidence}",
            confidence="high" if winner.score >= 3.5 else "medium",
            adopted_label=winner.label,
        )
        adopted_path = str(saved) if saved else None

    return {
        "best_label": winner.label,
        "best_score": winner.score,
        "composed_guidance": composed,
        "adopted_path": adopted_path,
        "probes": [
            {
                "label": o.label,
                "score": o.score,
                "status": o.status,
                "evidence": o.evidence,
            }
            for o in outcomes
        ],
    }
