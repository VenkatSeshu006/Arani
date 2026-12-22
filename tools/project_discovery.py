
"""Conservative project discovery for Arani.

Detects project roots inside the configured workspace and safely resolves
the project most likely associated with a user's task.

This module performs read-only filesystem inspection.
"""

from __future__ import annotations

import os
import re
from pathlib import Path


# Strong markers: reasonably reliable indicators of a project root.
STRONG_PROJECT_MARKERS = {
    "pyproject.toml",
    "package.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "cargo.toml",
    "go.mod",
    "composer.json",
    "gemfile",
    "cmakelists.txt",
    "manage.py",
}

# Weak markers are not enough on their own to classify a folder as a project.
WEAK_PROJECT_MARKERS = {
    "requirements.txt",
    "makefile",
}

# Directories Arani should not scan.
IGNORED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "env",
    ".env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    "coverage",
    ".next",
    ".nuxt",
    "vendor",
    ".idea",
    ".vscode",
}

MAX_SCAN_DEPTH = 10
MAX_PROJECT_CHILDREN_FOR_MATCH = 256
NON_SPECIFIC_CHILD_NAMES = {
    "app",
    "build",
    "dist",
    "index",
    "lib",
    "main",
    "node_modules",
    "readme",
    "src",
    "test",
    "tests",
    "vendor",
}


class ProjectDiscovery:
    """Discover and resolve projects within Arani's workspace."""

    def __init__(self, workspace_root: str | Path):
        self.workspace_root = Path(workspace_root).expanduser().resolve()

    def _safe_resolve(self, path: str | Path) -> Path | None:
        """Resolve a path and reject workspace escapes."""
        try:
            candidate = (self.workspace_root / path).resolve()
            candidate.relative_to(self.workspace_root)
            return candidate
        except (ValueError, OSError, RuntimeError):
            return None

    def _is_ignored(self, directory_name: str) -> bool:
        return directory_name.lower() in IGNORED_DIRECTORIES

    def discover(self) -> list[str]:
        """Return detected project roots relative to the workspace."""

        projects: set[str] = set()

        if not self.workspace_root.exists():
            return []

        if not self.workspace_root.is_dir():
            return []

        for current_root, directory_names, file_names in os.walk(
            self.workspace_root,
            followlinks=False,
        ):
            current_path = Path(current_root)

            # Prune ignored folders in-place.
            directory_names[:] = [
                name
                for name in directory_names
                if not self._is_ignored(name)
            ]

            try:
                depth = len(current_path.relative_to(self.workspace_root).parts)
            except ValueError:
                directory_names[:] = []
                continue

            if depth >= MAX_SCAN_DEPTH:
                directory_names[:] = []

            # Only classify folders containing strong project markers.
            lowercase_files = {name.lower() for name in file_names}

            if STRONG_PROJECT_MARKERS.intersection(lowercase_files):
                try:
                    relative = current_path.relative_to(self.workspace_root)
                except ValueError:
                    continue

                # The workspace root itself is not an active project.
                if relative.parts:
                    projects.add(relative.as_posix())

        return sorted(projects, key=lambda item: item.lower())

    def resolve(self, task: str) -> str | None:
        """Resolve a project from task text.

        Resolution order:
        1. Exact relative project path mentioned in task.
        2. Unique project basename mentioned in task.
        3. Otherwise return None; never bind unrelated requests by workspace contents.
        """

        projects = self.discover()

        if not projects:
            return None

        task_text = str(task or "").lower().replace("\\", "/")
        task_text = re.sub(r"\s+", " ", task_text).strip()

        # First: exact relative project path mention.
        for project in projects:
            normalized_project = project.lower()

            if normalized_project in task_text:
                return project

        # Second: match a project basename as a standalone token.
        basename_matches = []

        for project in projects:
            project_name = Path(project).name.lower()

            pattern = (
                r"(?<![a-zA-Z0-9_.-])"
                + re.escape(project_name)
                + r"(?![a-zA-Z0-9_.-])"
            )

            if re.search(pattern, task_text):
                basename_matches.append(project)

        # A basename is only valid when it uniquely identifies a project.
        if len(basename_matches) == 1:
            return basename_matches[0]

        if len(basename_matches) > 1:
            return None

        # A task may name a package/module rather than the containing project.
        # Resolve only a unique match among direct project children.
        artifact_matches = []
        for project in projects:
            project_root = self._safe_resolve(project)
            if project_root is None:
                continue
            try:
                for index, child in enumerate(project_root.iterdir()):
                    if index >= MAX_PROJECT_CHILDREN_FOR_MATCH:
                        break
                    if child.name.startswith("."):
                        continue
                    name = child.stem if child.is_file() else child.name
                    name = name.lower()
                    if name in NON_SPECIFIC_CHILD_NAMES or len(name) < 3:
                        continue
                    pattern = (
                        r"(?<![a-zA-Z0-9_.-])"
                        + re.escape(name)
                        + r"(?![a-zA-Z0-9_.-])"
                    )
                    if re.search(pattern, task_text):
                        artifact_matches.append(project)
                        break
            except OSError:
                continue

        if len(artifact_matches) == 1:
            return artifact_matches[0]

        # A sole discovered project is not evidence that the request concerns it.
        return None
