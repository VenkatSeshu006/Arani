from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Skill:
    name: str
    description: str
    tags: list[str] = field(default_factory=list)
    path: Path | None = None
    instructions: str = ""

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "tags": self.tags,
            "path": str(self.path) if self.path else None,
        }