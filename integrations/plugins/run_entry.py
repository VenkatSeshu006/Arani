"""Invoke a packaged CLI inside its own environment after staging has moved."""
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path

if __name__ == "__main__":
    project = tomllib.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["project"]
    name, = project["scripts"]
    entry, = distribution(project["name"]).entry_points.select(group="console_scripts", name=name)
    sys.argv = [name, *sys.argv[2:]]
    sys.exit(entry.load()())
