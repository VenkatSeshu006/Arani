"""Type-aware semantic chunker enforcing both token and character caps.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_SENTENCE_SPLIT_RE = re.compile(r'(?<=[.!?])\s+(?=[A-Z"])')
_SECTION_RE = re.compile(r"(?m)(?=^##\s+)")
_REPLY_BOUNDARY_RE = re.compile(r"(?m)^On .+wrote:\s*$")
_SENTENCE_END_RE = re.compile(r"[.!?](?:\s|$)")


@dataclass(slots=True)
class ChunkResult:
    content: str
    index: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


def _count_tokens(text: str) -> int:
    return len(text.split())


def _accumulate_capped(
    segments: list[str],
    *,
    max_tokens: int,
    max_chars: int,
    sep: str = "\n\n",
) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    cur_tokens = 0
    cur_chars = 0
    for seg in segments:
        s = seg.strip()
        if not s:
            continue
        st = _count_tokens(s)
        sc = len(s)
        sep_len = len(sep) if current else 0
        if current and (cur_tokens + st > max_tokens or cur_chars + sep_len + sc > max_chars):
            chunks.append(sep.join(current))
            current = [s]
            cur_tokens = st
            cur_chars = sc
        else:
            current.append(s)
            cur_tokens += st
            cur_chars += sep_len + sc
    if current:
        chunks.append(sep.join(current))
    return chunks


def _force_split(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    out: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + max_chars, n)
        if end < n:
            window = text[start:end]
            matches = list(_SENTENCE_END_RE.finditer(window))
            if matches:
                cut = start + matches[-1].end()
            else:
                space = window.rfind(" ", len(window) // 2)
                cut = start + space + 1 if space > 0 else end
        else:
            cut = n
        piece = text[start:cut].strip()
        if piece:
            out.append(piece)
        start = max(cut, start + 1)
    return out


class SemanticChunker:
    def __init__(self, max_tokens: int = 300, max_chars: int = 1800) -> None:
        self.max_tokens = max(16, int(max_tokens))
        self.max_chars = max(64, int(max_chars))

    def chunk(self, text: str, doc_type: str = "document") -> list[ChunkResult]:
        clean = str(text or "").strip()
        if not clean:
            return []
        kind = str(doc_type or "document").lower()
        if kind in {"event", "contact"}:
            return [ChunkResult(content=clean, index=0, metadata={"doc_type": kind})]

        if kind == "email":
            raw_parts = _REPLY_BOUNDARY_RE.split(clean)
        elif kind == "message":
            raw_parts = clean.split("\n\n")
        else:
            raw_parts = _SECTION_RE.split(clean)

        expanded: list[str] = []
        for part in raw_parts:
            p = part.strip()
            if not p:
                continue
            if _count_tokens(p) <= self.max_tokens and len(p) <= self.max_chars:
                expanded.append(p)
                continue
            paras = [x.strip() for x in p.split("\n\n") if x.strip()]
            for para in paras:
                if _count_tokens(para) <= self.max_tokens and len(para) <= self.max_chars:
                    expanded.append(para)
                else:
                    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(para) if s.strip()]
                    for sent in sentences:
                        expanded.extend(_force_split(sent, self.max_chars))

        merged = _accumulate_capped(expanded, max_tokens=self.max_tokens, max_chars=self.max_chars)
        return [ChunkResult(content=c, index=i, metadata={"doc_type": kind}) for i, c in enumerate(merged)]
