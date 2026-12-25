from pathlib import Path
import re

import yaml

from skills.models import Skill

# Cache parsed SKILL.md objects by (resolved_path, mtime_ns) to avoid repeated YAML parsing.
_SKILL_PARSE_CACHE: dict[Path, tuple[int, Skill]] = {}


class SkillLoader:
    def __init__(self, library_path: str | Path | None = None):
        if library_path is None:
            library_path = Path(__file__).resolve().parent / "library"

        self.library_path = Path(library_path).resolve()
        self.library_path.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _default_library_path() -> Path:
        return (Path(__file__).resolve().parent / "library").resolve()

    def _enabled_plugin_roots(self) -> list[Path]:
        if self.library_path != self._default_library_path():
            return []
        try:
            from integrations.plugins.manager import PluginManager
            return list(PluginManager().enabled_skill_roots())
        except Exception:
            return []

    def _safe_skill_path(self, name: str, root: Path | None = None) -> Path:
        if not name or not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
            raise ValueError("Invalid skill name.")

        base = (root or self.library_path).resolve()
        path = (base / name).resolve()

        try:
            path.relative_to(base)
        except ValueError:
            raise ValueError("Skill path is outside the library.") from None

        return path

    @staticmethod
    def _parse_skill_file(skill_file: Path, skill_dir: Path) -> Skill:
        resolved_file = skill_file.resolve()
        mtime_ns = resolved_file.stat().st_mtime_ns
        cached = _SKILL_PARSE_CACHE.get(resolved_file)
        if cached is not None and cached[0] == mtime_ns:
            return cached[1]

        content = resolved_file.read_text(encoding="utf-8")

        if not content.startswith("---"):
            raise ValueError(f"Missing YAML frontmatter: {skill_file}")

        parts = content.split("---", 2)
        if len(parts) != 3:
            raise ValueError(f"Invalid frontmatter format: {skill_file}")

        metadata = yaml.safe_load(parts[1]) or {}
        instructions = parts[2].strip()

        if not isinstance(metadata, dict):
            raise ValueError("Skill metadata must be a YAML mapping.")

        name = metadata.get("name")
        description = metadata.get("description")
        tags = metadata.get("tags", [])

        if not isinstance(name, str) or not name.strip():
            raise ValueError("Skill metadata requires a valid name.")

        if not isinstance(description, str) or not description.strip():
            raise ValueError("Skill metadata requires a description.")

        if not isinstance(tags, list) or not all(
            isinstance(tag, str) for tag in tags
        ):
            raise ValueError("Skill tags must be a list of strings.")

        skill = Skill(
            name=name.strip(),
            description=description.strip(),
            tags=tags,
            path=skill_dir.resolve(),
            instructions=instructions,
        )
        _SKILL_PARSE_CACHE[resolved_file] = (mtime_ns, skill)
        return skill

    def _brain_skill_roots(self) -> list[Path]:
        try:
            from memory.second_brain import DEFAULT_CONFIG_PATH, resolve_brain
            import yaml as _yaml

            cfg_path = DEFAULT_CONFIG_PATH
            if not cfg_path.is_file():
                return []
            cfg = _yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
            sb = cfg.get("second_brain") if isinstance(cfg, dict) else None
            if not isinstance(sb, dict) or not sb.get("enabled"):
                return []
            brain = resolve_brain(sb)
            skills_dir = Path(brain["skills"]) if brain and brain.get("skills") else None
            return [skills_dir] if skills_dir and skills_dir.is_dir() else []
        except Exception:
            return []

    def discover(self) -> list[Skill]:
        skills = []
        brain_roots = self._brain_skill_roots()
        roots = [self.library_path, *self._enabled_plugin_roots(), *brain_roots]
        external_roots = {r.resolve() for r in brain_roots}

        from security.prompt_guard import is_safe_skill_text

        seen_names = set()
        for root in roots:
            if not root.is_dir():
                continue
            is_external = root.resolve() in external_roots
            for skill_dir in sorted(root.iterdir()):
                if not skill_dir.is_dir():
                    continue

                skill_file = skill_dir / "SKILL.md"
                if not skill_file.is_file() or not skill_file.resolve().is_relative_to(root.resolve()):
                    continue

                try:
                    if is_external and not is_safe_skill_text(skill_file.read_text(encoding="utf-8")):
                        continue
                    skill = self._parse_skill_file(skill_file, skill_dir)
                    if skill.name not in seen_names:
                        seen_names.add(skill.name)
                        skills.append(skill)
                except (ValueError, yaml.YAMLError, OSError):
                    continue

        return skills

    def list_skills(self) -> list[dict]:
        return [skill.to_dict() for skill in self.discover()]

    def search(self, query: str) -> list[Skill]:
        query_terms = query.lower().split()
        if not query_terms:
            return []

        results = []

        for skill in self.discover():
            searchable = " ".join(
                [skill.name, skill.description, *skill.tags]
            ).lower()

            score = sum(term in searchable for term in query_terms)

            if score:
                results.append((score, skill))

        results.sort(key=lambda item: (-item[0], item[1].name))
        return [skill for _, skill in results]

    def load(self, name: str) -> Skill:
        skill_dir = self._safe_skill_path(name)
        if not skill_dir.is_dir():
            for root in self._enabled_plugin_roots():
                candidate = self._safe_skill_path(name, root=root)
                if candidate.is_dir() and (candidate / "SKILL.md").is_file():
                    skill_dir = candidate
                    break

        skill_file = skill_dir / "SKILL.md"

        if not skill_dir.is_dir():
            raise FileNotFoundError(f"Skill not found: {name}")

        if not skill_file.is_file():
            raise FileNotFoundError(f"SKILL.md not found for: {name}")

        skill = self._parse_skill_file(skill_file, skill_dir)

        if skill_dir.name != name:
            raise ValueError("Skill directory and requested name do not match.")

        return skill