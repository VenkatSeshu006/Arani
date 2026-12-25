"""Compact browser accessibility-tree formatter for small local models.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

from typing import Any


def count_axtree_nodes(node: dict[str, Any] | None) -> int:
    if not isinstance(node, dict):
        return 0
    children = node.get("children") or []
    return 1 + sum(count_axtree_nodes(c) for c in children if isinstance(c, dict))


def format_axtree(node: dict[str, Any] | None, *, depth: int = 0, max_depth: int = 10) -> str:
    """Format a Playwright accessibility snapshot dict as compact indented text."""
    if not isinstance(node, dict) or depth >= max_depth:
        return ""
    indent = "  " * depth
    role = str(node.get("role") or "unknown")
    name = str(node.get("name") or "")
    value = node.get("value")
    parts = [f"{indent}[{role}]"]
    if name:
        parts.append(f' "{name}"')
    if value is not None and str(value) != "":
        parts.append(f" value={value}")
    lines = ["".join(parts)]
    for child in node.get("children") or []:
        if isinstance(child, dict):
            sub = format_axtree(child, depth=depth + 1, max_depth=max_depth)
            if sub:
                lines.append(sub)
    return "\n".join(lines)
