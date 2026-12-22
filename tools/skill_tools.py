"""Tools allowing Arani agents to inspect, author, and refine reusable skills."""

from __future__ import annotations

from pathlib import Path


class SkillTools:
    """Bounded local skill library management tool."""

    OPERATIONS = {"list", "read", "create", "patch"}

    def __init__(self, library_path: str | Path | None = None):
        self.library_path = library_path

    def manage_skills(
        self,
        operation: str,
        name: str | None = None,
        description: str | None = None,
        instructions: str | None = None,
        append_note: str | None = None,
        tags: list[str] | None = None,
    ) -> dict:
        from skills.manager import SkillManager

        op = str(operation or "").strip().lower()
        if op not in self.OPERATIONS:
            raise ValueError(f"Unsupported skill operation: {operation}")

        manager = SkillManager(library_path=self.library_path)

        if op == "list":
            skills = manager.list_skills()
            return {
                "count": len(skills),
                "skills": [
                    {
                        "name": s["name"],
                        "description": s["description"],
                        "tags": s["tags"],
                    }
                    for s in skills
                ],
            }

        if not name or not isinstance(name, str):
            raise ValueError("Skill name is required for this operation.")

        if op == "read":
            return {"skill": manager.get_skill(name)}

        if op == "create":
            if not description or not instructions:
                raise ValueError("description and instructions are required to create a skill.")
            return manager.create_skill(
                name=name,
                description=description,
                instructions=instructions,
                tags=tags,
                overwrite=False,
            )

        return manager.patch_skill(
            name=name,
            instructions=instructions,
            append_note=append_note,
            description=description,
            tags=tags,
        )
