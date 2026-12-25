"""Zero-LLM progressive context compression for small local models.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

import json
from typing import Any

TOOL_OUTPUT_MAX = 2000


def rule_based_precompress(messages: list[dict[str, Any]], max_tool_chars: int = TOOL_OUTPUT_MAX) -> list[dict[str, Any]]:
    """Truncate oversized tool outputs without calling an LLM."""
    out: list[dict[str, Any]] = []
    for msg in messages:
        content = str(msg.get("content") or "")
        if msg.get("role") == "tool" and len(content) > max_tool_chars:
            suffix = "\n[...truncated]"
            try:
                compact = json.dumps(json.loads(content), separators=(",", ":"))
                truncated = compact[:max_tool_chars] + suffix
            except (json.JSONDecodeError, TypeError):
                truncated = content[:max_tool_chars] + suffix
            out.append({**msg, "content": truncated})
        else:
            out.append(dict(msg))
    return out


def session_consolidation(messages: list[dict[str, Any]], threshold: float = 0.5) -> list[dict[str, Any]]:
    """Summarize the oldest fraction of turns into a single system message."""
    if not messages:
        return []
    split = int(len(messages) * max(0.0, min(1.0, threshold)))
    old = messages[:split]
    recent = messages[split:]
    if not old:
        return [dict(m) for m in messages]
    lines = [f"- [{m.get('role', 'user')}]: {str(m.get('content') or '')[:100]}..." for m in old]
    return [{"role": "system", "content": "Summary of earlier conversation:\n" + "\n".join(lines)}] + [
        dict(m) for m in recent
    ]


def tiered_summaries(messages: list[dict[str, Any]], threshold: float = 0.6) -> list[dict[str, Any]]:
    """Progressive compression: L2 one-liners (oldest) -> L1 paragraphs (mid) -> L0 full (recent)."""
    if not messages:
        return []
    n = len(messages)
    t = max(0.0, min(1.0, threshold))
    l2_end = int(n * t * 0.5)
    l1_end = int(n * t)
    l2_msgs = messages[:l2_end]
    l1_msgs = messages[l2_end:l1_end]
    l0_msgs = messages[l1_end:]
    result: list[dict[str, Any]] = []
    if l2_msgs:
        one_liners = "; ".join(f"{m.get('role', 'user')}: {str(m.get('content') or '')[:50]}" for m in l2_msgs)
        result.append({"role": "system", "content": f"[Oldest context] {one_liners}"})
    if l1_msgs:
        paragraphs = "\n".join(f"- {m.get('role', 'user')}: {str(m.get('content') or '')[:200]}" for m in l1_msgs)
        result.append({"role": "system", "content": f"[Earlier context]\n{paragraphs}"})
    result.extend(dict(m) for m in l0_msgs)
    return result
