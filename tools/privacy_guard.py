"""Fail-closed per-frame privacy mask guard for single-app capture.

Adapted from Open Skydive (MIT).
"""

from __future__ import annotations

import time
from io import BytesIO
from typing import Iterable, Sequence

from PIL import Image, ImageChops, ImageDraw

LIT = 24


def _clean_rects(rects: Iterable[Sequence[int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for r in rects:
        if len(r) == 4 and r[2] > 0 and r[3] > 0:
            out.append([int(v) for v in r])
    return out


def _lit_outside_gray(gray: Image.Image, rects: list[list[int]], pad: int = 6) -> float:
    keep = Image.new("L", gray.size, 255)
    draw = ImageDraw.Draw(keep)
    for x, y, w, h in rects:
        draw.rectangle((x - pad, y - pad, x + w + pad, y + h + pad), fill=0)
    outside = keep.histogram()[255]
    lit = gray.point(lambda v: 255 if v > LIT else 0)
    return ImageChops.multiply(lit, keep).histogram()[255] / max(1, outside)


def lit_outside_rects(jpeg_bytes: bytes, rects: Iterable[Sequence[int]], pad: int = 6) -> float:
    """Fraction of lit pixels outside the union of [x, y, w, h] rects."""
    with Image.open(BytesIO(jpeg_bytes)) as im:
        return _lit_outside_gray(im.convert("L"), _clean_rects(rects), pad=pad)


class FrameGuard:
    """Allow a frame only if pixels outside target-app window rects stay dark."""

    def __init__(
        self,
        rects: Iterable[Sequence[int]] | None = None,
        size: tuple[int, int] | None = None,
        limit: float = 0.005,
        max_held_s: float = 2.0,
    ):
        self.by_size: dict[tuple[int, int], list[list[int]]] = {}
        self.unknown: tuple[int, int] | None = None
        self.any_size = _clean_rects(rects or []) if size is None else []
        if size is not None:
            self.learn(size, rects or [])
        self.limit = float(limit)
        self.max_held_s = float(max_held_s)
        self.passed = 0
        self.blocked = 0
        self.held = 0
        self.held_since: float | None = None
        self.tripped: str | None = None
        self.worst = 0.0

    def learn(self, size: tuple[int, int], rects: Iterable[Sequence[int]]) -> None:
        cleaned = _clean_rects(rects)
        if cleaned and len(size) == 2:
            key = (int(size[0]), int(size[1]))
            self.by_size[key] = cleaned
            if self.unknown == key:
                self.unknown = None

    def held_too_long(self, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        if not self.tripped and self.held_since is not None and t - self.held_since > self.max_held_s:
            self.tripped = f"frames held (unknown size) for over {self.max_held_s:g} s"
        return bool(self.tripped)

    def __call__(self, jpeg_bytes: bytes, now: float | None = None) -> bool:
        if self.tripped:
            self.blocked += 1
            return False
        t = time.monotonic() if now is None else now
        with Image.open(BytesIO(jpeg_bytes)) as im:
            size = im.size
            rects = self.by_size.get(size) or self.any_size
            frac = _lit_outside_gray(im.convert("L"), rects) if rects else 1.0
        if not rects:
            self.unknown = size
            self.held += 1
            if self.held_since is None:
                self.held_since = t
            elif t - self.held_since > self.max_held_s:
                self.tripped = f"frames held (unknown size {size[0]}x{size[1]}) for over {self.max_held_s:g} s"
            return False
        self.held_since = None
        self.worst = max(self.worst, frac)
        if frac <= self.limit:
            self.passed += 1
            return True
        self.blocked += 1
        self.tripped = f"{size[0]}x{size[1]} frame {frac:.2%} lit outside target windows"
        return False
