"""Deterministic design tokens and read-only layout diagnostics for Office artifacts."""

from __future__ import annotations

from pathlib import Path
from typing import Any


THEMES: dict[str, dict[str, str]] = {
    "arani-modern": {"ink": "132E3A", "paper": "F6F8F5", "accent": "007D70", "muted": "92E2CF", "font": "Segoe UI"},
    "midnight": {"ink": "E6EDF3", "paper": "0B0E14", "accent": "79C0FF", "muted": "D2A8FF", "font": "Segoe UI"},
    "paper": {"ink": "202124", "paper": "FFFFFF", "accent": "1A73E8", "muted": "5F6368", "font": "Aptos"},
}


def point_lines(text):
    """Conservative wrap estimate for the 10.75 inch body column."""
    from textwrap import wrap
    from unicodedata import east_asian_width
    weighted = "".join("WW" if east_asian_width(c) in "WF" or c in "WM" else c for c in text)
    return sum(max(1, len(wrap(line, width=56))) for line in weighted.split("\n"))


def paginate_points(points):
    """Preserve whole points and their order within a readable slide budget."""
    groups = [[]]
    lines = 0
    for point in points:
        cost = point_lines(point)
        if groups[-1] and (len(groups[-1]) >= 5 or lines + cost > 10):
            groups.append([])
            lines = 0
        groups[-1].append(point)
        lines += cost
    return groups


def validate_slide_content(slides: list[dict[str, Any]]) -> dict[str, Any]:
    """Flag sparse/overloaded slide content before rendering; does not rewrite it."""
    findings: list[dict[str, Any]] = []
    if not isinstance(slides, list) or not slides:
        return {"passed": False, "findings": [{"kind": "empty", "slide": None, "detail": "Provide at least one slide."}]}
    for index, slide in enumerate(slides, 1):
        if not isinstance(slide, dict):
            findings.append({"kind": "invalid", "slide": index, "detail": "Slide must be an object."})
            continue
        title = str(slide.get("title") or "").strip()
        points = slide.get("bullets") or slide.get("content") or slide.get("subtitle") or []
        if isinstance(points, str):
            points = [line.strip() for line in points.splitlines() if line.strip()]
        if not isinstance(points, list):
            findings.append({"kind": "invalid", "slide": index, "detail": "Slide content must be a list of text points."})
            continue
        if len(title) > 90:
            findings.append({"kind": "long_title", "slide": index, "detail": "Title exceeds 90 characters; shorten or split the idea."})
        if len(points) > 5:
            findings.append({"kind": "dense_slide", "slide": index, "detail": "More than five points; split into multiple slides."})
        for point_index, point in enumerate(points, 1):
            if not isinstance(point, str):
                findings.append({"kind": "invalid", "slide": index, "detail": f"Point {point_index} is not text."})
            elif len(point.strip()) > 180:
                findings.append({"kind": "long_point", "slide": index, "detail": f"Point {point_index} exceeds 180 characters; shorten or move detail to notes/document."})
    return {"passed": not findings, "findings": findings, "slide_count": len(slides), "theme_options": sorted(THEMES)}


def inspect_pptx_layout(path: str | Path) -> dict[str, Any]:
    """Read a PPTX and report slide density, off-canvas elements, and overlap risks."""
    from pptx import Presentation

    source = Path(path).resolve(strict=True)
    deck = Presentation(str(source))
    width, height = deck.slide_width, deck.slide_height
    slides: list[dict[str, Any]] = []
    for slide_number, slide in enumerate(deck.slides, 1):
        texts = [shape.text.strip() for shape in slide.shapes if getattr(shape, "has_text_frame", False) and shape.text.strip()]
        shapes = [shape for shape in slide.shapes if getattr(shape, "width", 0) and getattr(shape, "height", 0)]
        issues: list[dict[str, Any]] = []
        for shape_index, shape in enumerate(shapes):
            if shape.left < 0 or shape.top < 0 or shape.left + shape.width > width or shape.top + shape.height > height:
                issues.append({"kind": "off_canvas", "shape": shape.name})
            if getattr(shape, "has_text_frame", False) and len(shape.text.strip()) > 320:
                issues.append({"kind": "text_density", "shape": shape.name, "characters": len(shape.text.strip())})
            for other in shapes[shape_index + 1:]:
                left = max(shape.left, other.left)
                top = max(shape.top, other.top)
                right = min(shape.left + shape.width, other.left + other.width)
                bottom = min(shape.top + shape.height, other.top + other.height)
                if right > left and bottom > top:
                    overlap = ((right - left) * (bottom - top)) / min(shape.width * shape.height, other.width * other.height)
                    if overlap >= 0.2 and getattr(shape, "has_text_frame", False) and getattr(other, "has_text_frame", False):
                        issues.append({"kind": "text_overlap", "shapes": [shape.name, other.name], "overlap_ratio": round(overlap, 3)})
        slides.append({"slide": slide_number, "text_characters": sum(map(len, texts)),
                       "text_blocks": len(texts), "shape_count": len(shapes), "issues": issues})
    all_issues = [{"slide": item["slide"], **issue} for item in slides for issue in item["issues"]]
    suggestions = [
        {"slide": item["slide"], "action": "split_or_reflow", "reason": issue["kind"]}
        for item in slides for issue in item["issues"]
    ]
    return {"path": str(source), "slide_count": len(slides), "passed": not all_issues,
            "slides": slides, "findings": all_issues, "redesign_suggestions": suggestions,
            "note": "Suggestions are diagnostic only; no artifact was changed."}
