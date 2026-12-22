"""Arani Playbooks: procedural workflow authoring, patching, and promotion."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import shutil

import yaml

from skills.loader import SkillLoader


MAX_SKILL_INSTRUCTIONS_CHARS = 12_000


class SkillManager:
    """Create, update, inspect, and promote reusable local SKILL.md blueprints."""

    def __init__(self, library_path: str | Path | None = None):
        self.loader = SkillLoader(library_path=library_path)

    def _archive_root(self) -> Path:
        return self.loader.library_path.parent / ".archive"

    def _drafts_root(self) -> Path:
        return self.loader.library_path.parent / ".drafts"

    @staticmethod
    def _validate_safe_id(value: str, label: str = "identifier") -> str:
        clean = str(value or "").strip()
        if not clean or not re.fullmatch(r"[a-zA-Z0-9_.-]+", clean) or ".." in clean:
            raise ValueError(f"Invalid {label}: {value!r}")
        return clean

    def _archive_skill_file(self, slug: str, skill_file: Path | None = None) -> Path | None:
        """Archive current SKILL.md to .archive/<slug>/<timestamp>/SKILL.md (keep newest 10)."""
        if skill_file is None:
            skill_file = self.loader._safe_skill_path(slug) / "SKILL.md"
        if not skill_file.is_file():
            return None

        skill_archive_dir = self._archive_root() / slug
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        version_dir = skill_archive_dir / stamp
        version_dir.mkdir(parents=True, exist_ok=True)
        archived_file = version_dir / "SKILL.md"
        shutil.copy2(skill_file, archived_file)

        versions = sorted(
            (d for d in skill_archive_dir.iterdir() if d.is_dir() and (d / "SKILL.md").is_file()),
            key=lambda d: d.name,
            reverse=True,
        )
        for old_dir in versions[10:]:
            shutil.rmtree(old_dir, ignore_errors=True)

        return archived_file

    @staticmethod
    def slugify(name: str) -> str:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(name or "").strip().lower()).strip("-_")
        if not slug:
            raise ValueError("Skill name must contain letters or digits.")
        return slug[:64]

    @staticmethod
    def _clean_tags(tags: list[str] | str | None) -> list[str]:
        if tags is None:
            return []
        if isinstance(tags, str):
            raw = [part.strip() for part in tags.split(",")]
        elif isinstance(tags, list):
            raw = [str(part).strip() for part in tags]
        else:
            raise TypeError("tags must be a list of strings or comma-separated string.")
        seen: list[str] = []
        for item in raw:
            if item and "\0" not in item and item not in seen:
                seen.append(item[:40])
        return seen[:12]

    @classmethod
    def _render_skill_md(
        cls,
        *,
        name: str,
        description: str,
        tags: list[str],
        instructions: str,
    ) -> str:
        clean_desc = " ".join(str(description or "").split())[:300]
        if not clean_desc:
            raise ValueError("Skill description cannot be empty.")
        clean_body = str(instructions or "").strip()
        if not clean_body or "\0" in clean_body:
            raise ValueError("Skill instructions must be non-empty plain text/markdown.")
        if len(clean_body) > MAX_SKILL_INSTRUCTIONS_CHARS:
            raise ValueError(f"Skill instructions exceed {MAX_SKILL_INSTRUCTIONS_CHARS} characters.")
        frontmatter = yaml.safe_dump(
            {
                "name": name,
                "description": clean_desc,
                "tags": tags,
                "updated_at": datetime.now().astimezone().isoformat(),
            },
            sort_keys=False,
        ).strip()
        return f"---\n{frontmatter}\n---\n\n{clean_body}\n"

    def list_skills(self) -> list[dict]:
        items = []
        for skill in self.loader.discover():
            items.append({
                **skill.to_dict(),
                "instructions": skill.instructions,
            })
        return items

    def get_skill(self, name: str) -> dict:
        slug = self.slugify(name)
        skill = self.loader.load(slug)
        return {**skill.to_dict(), "instructions": skill.instructions}

    def create_skill(
        self,
        name: str,
        description: str,
        instructions: str,
        tags: list[str] | str | None = None,
        overwrite: bool = False,
    ) -> dict:
        slug = self.slugify(name)
        skill_dir = self.loader._safe_skill_path(slug)
        skill_file = skill_dir / "SKILL.md"
        if skill_file.exists() and not overwrite:
            raise FileExistsError(f"Skill '{slug}' already exists. Use patch_skill or overwrite=True.")
        clean_tags = self._clean_tags(tags)
        rendered = self._render_skill_md(
            name=slug,
            description=description,
            tags=clean_tags,
            instructions=instructions,
        )
        skill_dir.mkdir(parents=True, exist_ok=True)
        skill_file.write_text(rendered, encoding="utf-8")
        return {
            "saved": True,
            "created": not overwrite,
            "skill": self.get_skill(slug),
        }

    def patch_skill(
        self,
        name: str,
        instructions: str | None = None,
        append_note: str | None = None,
        description: str | None = None,
        tags: list[str] | str | None = None,
    ) -> dict:
        slug = self.slugify(name)
        existing = self.loader.load(slug)
        new_desc = description if description is not None else existing.description
        new_tags = self._clean_tags(tags) if tags is not None else list(existing.tags)
        new_body = existing.instructions if instructions is None else str(instructions)
        if append_note and str(append_note).strip():
            stamp = datetime.now().strftime("%Y-%m-%d")
            new_body = f"{new_body.rstrip()}\n\n### Refinement ({stamp})\n- {str(append_note).strip()}\n"
        rendered = self._render_skill_md(
            name=slug,
            description=new_desc,
            tags=new_tags,
            instructions=new_body,
        )
        skill_file = self.loader._safe_skill_path(slug) / "SKILL.md"
        self._archive_skill_file(slug, skill_file)
        skill_file.write_text(rendered, encoding="utf-8")
        return {
            "saved": True,
            "patched": True,
            "skill": self.get_skill(slug),
        }

    def delete_skill(self, name: str) -> dict:
        slug = self.slugify(name)
        skill_dir = self.loader._safe_skill_path(slug)
        if not skill_dir.is_dir():
            return {"deleted": False, "name": slug}
        self._archive_skill_file(slug, skill_dir / "SKILL.md")
        shutil.rmtree(skill_dir)
        return {
            "deleted": True,
            "name": slug,
        }

    def list_skill_versions(self, name: str) -> list[str]:
        """List archived version IDs for a skill, newest first."""
        slug = self.slugify(name)
        skill_archive_dir = self._archive_root() / slug
        if not skill_archive_dir.is_dir():
            return []
        return sorted(
            (d.name for d in skill_archive_dir.iterdir() if d.is_dir() and (d / "SKILL.md").is_file()),
            reverse=True,
        )

    def restore_skill_version(self, name: str, version_id: str | None = None) -> dict:
        """Restore a skill's SKILL.md from .archive/<name>/<version_id> (latest if None)."""
        slug = self.slugify(name)
        skill_archive_dir = self._archive_root() / slug
        if not skill_archive_dir.is_dir():
            raise FileNotFoundError(f"No archived versions found for skill '{slug}'.")

        versions = self.list_skill_versions(slug)
        if not versions:
            raise FileNotFoundError(f"No archived versions found for skill '{slug}'.")

        if version_id is None:
            chosen = versions[0]
        else:
            chosen = self._validate_safe_id(version_id, label="version_id")
            if chosen not in versions:
                raise FileNotFoundError(f"Archived version '{chosen}' not found for skill '{slug}'.")

        archived_file = skill_archive_dir / chosen / "SKILL.md"
        archived_bytes = archived_file.read_bytes()
        skill_dir = self.loader._safe_skill_path(slug)
        skill_file = skill_dir / "SKILL.md"
        if skill_file.is_file():
            self._archive_skill_file(slug, skill_file)
        skill_dir.mkdir(parents=True, exist_ok=True)
        skill_file.write_bytes(archived_bytes)
        return {
            "restored": True,
            "name": slug,
            "version_id": chosen,
            "skill": self.get_skill(slug),
        }

    def create_draft(
        self,
        name: str,
        description: str,
        instructions: str,
        tags: list[str] | str | None = None,
    ) -> dict:
        """Create a pending skill draft in skills/.drafts/<draft_id>/SKILL.md."""
        slug = self.slugify(name)
        clean_tags = self._clean_tags(tags)
        rendered = self._render_skill_md(
            name=slug,
            description=description,
            tags=clean_tags,
            instructions=instructions,
        )
        draft_id = f"{slug}-{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}"
        draft_dir = self._drafts_root() / draft_id
        draft_dir.mkdir(parents=True, exist_ok=True)
        draft_file = draft_dir / "SKILL.md"
        draft_file.write_text(rendered, encoding="utf-8")
        return {
            "draft_id": draft_id,
            "name": slug,
            "description": " ".join(str(description or "").split())[:300],
            "tags": clean_tags,
            "path": str(draft_file),
        }

    def list_drafts(self) -> list[dict]:
        """List all pending skill drafts from skills/.drafts/."""
        drafts_root = self._drafts_root()
        if not drafts_root.is_dir():
            return []
        items: list[dict] = []
        for draft_dir in sorted(drafts_root.iterdir()):
            if not draft_dir.is_dir():
                continue
            draft_file = draft_dir / "SKILL.md"
            if not draft_file.is_file():
                continue
            try:
                skill = self.loader._parse_skill_file(draft_file, draft_dir)
                items.append({
                    "draft_id": draft_dir.name,
                    "name": skill.name,
                    "description": skill.description,
                    "tags": list(skill.tags),
                    "instructions": skill.instructions,
                    "path": str(draft_file),
                })
            except (ValueError, yaml.YAMLError, OSError):
                continue
        return items

    def approve_draft(self, draft_id: str) -> dict:
        """Promote a draft from .drafts/<draft_id>/ into the skill library."""
        clean_id = self._validate_safe_id(draft_id, label="draft_id")
        draft_dir = self._drafts_root() / clean_id
        draft_file = draft_dir / "SKILL.md"
        if not draft_file.is_file():
            raise FileNotFoundError(f"Draft '{clean_id}' not found.")

        skill = self.loader._parse_skill_file(draft_file, draft_dir)
        slug = self.slugify(skill.name)
        existing_file = self.loader._safe_skill_path(slug) / "SKILL.md"
        if existing_file.is_file():
            self._archive_skill_file(slug, existing_file)

        res = self.create_skill(
            name=slug,
            description=skill.description,
            instructions=skill.instructions,
            tags=list(skill.tags),
            overwrite=True,
        )
        shutil.rmtree(draft_dir, ignore_errors=True)
        return {
            "approved": True,
            "draft_id": clean_id,
            "skill": res["skill"],
        }

    def discard_draft(self, draft_id: str) -> dict:
        """Delete a pending draft from .drafts/<draft_id>/."""
        clean_id = self._validate_safe_id(draft_id, label="draft_id")
        draft_dir = self._drafts_root() / clean_id
        if not draft_dir.is_dir():
            return {"discarded": False, "draft_id": clean_id}
        shutil.rmtree(draft_dir)
        return {"discarded": True, "draft_id": clean_id}

    def record_usage(self, name: str) -> None:
        """Increment usage metadata lightly for a procedural playbook."""
        try:
            slug = self.slugify(name)
            skill_file = self.loader._safe_skill_path(slug) / "SKILL.md"
            if not skill_file.is_file():
                return
            raw = skill_file.read_text(encoding="utf-8")
            if not raw.startswith("---"):
                return
            parts = raw.split("---", 2)
            if len(parts) != 3:
                return
            meta = yaml.safe_load(parts[1]) or {}
            if not isinstance(meta, dict):
                return
            meta["usage_count"] = int(meta.get("usage_count", 0) or 0) + 1
            meta["last_used_at"] = datetime.now().astimezone().isoformat()
            new_front = yaml.safe_dump(meta, sort_keys=False).strip()
            skill_file.write_text(f"---\n{new_front}\n---\n{parts[2].lstrip()}", encoding="utf-8")
        except Exception:
            pass

    def promote_session_to_skill(
        self,
        *,
        name: str,
        prompt: str,
        answer: str,
        tags: list[str] | str | None = None,
    ) -> dict:
        slug = self.slugify(name)
        title_summary = " ".join(str(prompt or "").split())[:180]
        clean_answer = str(answer or "").strip()[:8000]
        instructions = (
            f"## Goal\nReuse this proven Arani workflow when asked to: {title_summary}\n\n"
            f"## Procedure & Verified Pattern\n{clean_answer}\n"
        )
        return self.create_skill(
            name=slug,
            description=f"Procedural Arani playbook for: {title_summary[:140]}",
            tags=self._clean_tags(tags) or ["procedural", "promoted"],
            instructions=instructions,
            overwrite=True,
        )
