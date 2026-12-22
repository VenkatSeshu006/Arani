"""
Arani Skill Curator — background pruning of stale/unused skills.

Runs every N task completions. Archives SKILL.md files unused for 30+ days.
"""

import logging
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_ARCHIVE_AFTER_DAYS = 30
_RUN_EVERY_N_TASKS = 10


class SkillCurator:
    """Prunes stale skills from the library in a background thread."""

    def __init__(self, library_path: Path, idle_seconds: float = 30.0):
        self.library_path = Path(library_path)
        self.idle_seconds = float(idle_seconds)
        self._task_count = 0
        self._lock = threading.Lock()
        self._last_activity = time.monotonic()

    def touch_activity(self) -> None:
        """Record recent user/agent activity to defer idle-gated background review."""
        with self._lock:
            self._last_activity = time.monotonic()

    def record_task_completion(self, skill_name: str | None = None) -> None:
        """Call after each task finishes. Triggers idle-gated review every N tasks."""
        with self._lock:
            self._task_count += 1
            self._last_activity = time.monotonic()
            if self._task_count % _RUN_EVERY_N_TASKS == 0:
                threading.Thread(target=self._wait_for_idle_and_review, daemon=True).start()

    def _wait_for_idle_and_review(self) -> None:
        """Wait until idle_seconds have elapsed since last activity, then run _review()."""
        while True:
            with self._lock:
                elapsed = time.monotonic() - self._last_activity
            remaining = self.idle_seconds - elapsed
            if remaining <= 0:
                break
            time.sleep(remaining)
        self._review()

    def _review(self) -> None:
        """Archive skills unused for 30+ days."""
        if not self.library_path.exists():
            return
        now = datetime.now(timezone.utc)
        for skill_dir in self.library_path.iterdir():
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.exists():
                continue
            mtime = datetime.fromtimestamp(skill_md.stat().st_mtime, tz=timezone.utc)
            age_days = (now - mtime).days
            if age_days >= _ARCHIVE_AFTER_DAYS:
                archive = self.library_path.parent / "archive" / skill_dir.name
                archive.parent.mkdir(parents=True, exist_ok=True)
                try:
                    if archive.exists():
                        shutil.rmtree(archive)
                    skill_dir.rename(archive)
                    logger.info("Skill '%s' archived (unused %d days).", skill_dir.name, age_days)
                except Exception as exc:
                    logger.warning("Could not archive skill '%s': %s", skill_dir.name, exc)

    def run_background_review(self) -> None:
        """Call once from arani.py after session start to run initial review."""
        threading.Thread(target=self._review, daemon=True).start()

    def _archive_original(self, skill_name: str, skill_md: Path) -> Path:
        """Archive a SKILL.md into .archive/<skill_name>/<timestamp>/SKILL.md (keep newest 10)."""
        archive_base = self.library_path.parent / ".archive" / skill_name
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        version_dir = archive_base / stamp
        version_dir.mkdir(parents=True, exist_ok=True)
        dest = version_dir / "SKILL.md"
        shutil.copy2(skill_md, dest)

        versions = sorted(
            (d for d in archive_base.iterdir() if d.is_dir() and (d / "SKILL.md").is_file()),
            key=lambda d: d.name,
            reverse=True,
        )
        for old_dir in versions[10:]:
            shutil.rmtree(old_dir, ignore_errors=True)
        return dest

    def run_skill_diet(
        self,
        max_bytes: int = 12288,
        min_age_seconds: int = 86400,
        llm=None,
    ) -> list[str]:
        """Compress oversized, aged SKILL.md files by moving secondary ## sections to references/."""
        if not self.library_path.exists():
            return []

        now_ts = time.time()
        compressed: list[str] = []

        for skill_dir in sorted(self.library_path.iterdir()):
            if not skill_dir.is_dir():
                continue
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.is_file():
                continue

            stat = skill_md.stat()
            if stat.st_size <= max_bytes:
                continue
            if (now_ts - stat.st_mtime) < min_age_seconds:
                continue

            raw = skill_md.read_text(encoding="utf-8")
            frontmatter = ""
            body = raw
            if raw.startswith("---"):
                parts = raw.split("---", 2)
                if len(parts) == 3:
                    frontmatter = parts[1].strip()
                    body = parts[2]

            raw_chunks = re.split(r"(?m)^(?=## )", body)
            if raw_chunks and not raw_chunks[0].startswith("## "):
                preamble = raw_chunks[0]
                h2_sections = [c for c in raw_chunks[1:] if c.strip()]
            else:
                preamble = ""
                h2_sections = [c for c in raw_chunks if c.strip()]

            if len(h2_sections) <= 1:
                continue

            primary_section = h2_sections[0].rstrip()
            ref_links: list[str] = []
            ref_entries: list[tuple[str, str]] = []
            used_slugs: set[str] = set()

            for idx, section in enumerate(h2_sections[1:], start=1):
                first_line = section.splitlines()[0]
                heading = first_line[3:].strip() if first_line.startswith("## ") else f"Section {idx}"
                base_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", heading.lower()).strip("-_") or f"section-{idx}"
                slug = base_slug
                if slug in used_slugs:
                    slug = f"{base_slug}-{idx}"
                used_slugs.add(slug)

                ref_entries.append((slug, section.rstrip() + "\n"))
                ref_links.append(f"- [{heading}](references/{slug}.md)")

            body_parts = []
            if preamble.strip():
                body_parts.append(preamble.strip())
            body_parts.append(primary_section)
            body_parts.append("## References\n" + "\n".join(ref_links))
            slim_body = "\n\n".join(body_parts).strip()

            if frontmatter:
                slim_content = f"---\n{frontmatter}\n---\n\n{slim_body}\n"
            else:
                slim_content = f"{slim_body}\n"

            if llm is not None:
                try:
                    verdict = str(
                        llm.generate(
                            prompt=(
                                "Compare the original SKILL.md with the slimmed SKILL.md and reference links. "
                                "Reply 'OK' if no critical rules or constraints were dropped without a reference link, "
                                "or 'REJECT' / 'MISSING' if critical rules were lost.\n\n"
                                f"ORIGINAL:\n{raw}\n\nSLIMMED:\n{slim_content}"
                            ),
                            system_prompt="You are a strict skill-diet verifier. Reply with OK, REJECT, or MISSING.",
                            temperature=0.0,
                        )
                    ).strip().upper()
                except Exception as exc:
                    logger.warning("Skill diet LLM verification failed for '%s': %s", skill_dir.name, exc)
                    continue
                if "REJECT" in verdict or "MISSING" in verdict:
                    logger.info("Skill diet skipped '%s' after LLM verifier replied: %s", skill_dir.name, verdict)
                    continue

            self._archive_original(skill_dir.name, skill_md)

            references_dir = skill_dir / "references"
            references_dir.mkdir(parents=True, exist_ok=True)
            for slug, ref_text in ref_entries:
                ref_file = references_dir / f"{slug}.md"
                ref_file.write_text(ref_text, encoding="utf-8")

            skill_md.write_text(slim_content, encoding="utf-8")
            compressed.append(skill_dir.name)
            logger.info("Skill diet compressed '%s' (%d reference(s)).", skill_dir.name, len(ref_links))

        return compressed
