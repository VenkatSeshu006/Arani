"""Deterministic source-file resolution and quote verification inside a case folder."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re


MAX_QUOTE_CHARS = 400
_HYPHEN_BREAK_RE = re.compile(r"-\s*\r?\n\s*")
_SPACE_RE = re.compile(r"\s+")
_PUNCT_MAP = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u00a0": " ",
})
_PLAIN_SUFFIXES = {".txt", ".md", ".csv", ".json", ".log"}
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp"}


def normalize_for_match(text: str) -> str:
    """Normalize typography, PDF hyphen-newlines, whitespace, and case for quote checks."""
    cleaned = _HYPHEN_BREAK_RE.sub("", str(text or ""))
    cleaned = cleaned.translate(_PUNCT_MAP)
    return _SPACE_RE.sub(" ", cleaned).strip().lower()


def resolve_case_path(case_dir: Path, doc: str) -> Path:
    """Resolve `doc` strictly inside `case_dir`, rejecting absolute paths, `..`, and escaping symlinks."""
    raw = str(doc or "").strip()
    if not raw or "\0" in raw:
        raise ValueError("Document path is required.")
    candidate = Path(raw)
    if candidate.is_absolute() or (len(raw) >= 2 and raw[1] == ":"):
        raise ValueError(f"Absolute path not allowed: {doc}")
    if ".." in candidate.parts:
        raise ValueError(f"Path traversal not allowed: {doc}")
    root_resolved = Path(case_dir).resolve()
    target = (root_resolved / candidate).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError:
        raise ValueError(f"Path escapes case folder: {doc}") from None
    return target


def extract_source_pages(target: Path) -> tuple[list[tuple[int | None, str]], bool]:
    """Extract (page_number_or_None, text) pairs. Returns (pages, is_unsupported_scan)."""
    suffix = target.suffix.lower()
    if suffix in _IMAGE_SUFFIXES:
        return [], True
    if suffix in _PLAIN_SUFFIXES:
        return [(None, target.read_text(encoding="utf-8", errors="replace"))], False
    if suffix == ".docx":
        from tools.data_analysis import WorkspaceDataTools
        from tools.filesystem import AraniFilesystem

        extracted = WorkspaceDataTools(AraniFilesystem(target.parent)).extract_docx_text(target.name)
        return [(None, str(extracted.get("text", "")))], False
    if suffix == ".pdf":
        from pypdf import PdfReader

        raw = target.read_bytes()
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise ValueError("Encrypted PDFs are not supported.")
        pages = [(idx, (page.extract_text() or "")) for idx, page in enumerate(reader.pages, start=1)]
        if not any(text.strip() for _, text in pages):
            return [], True  # scanned image-only PDF
        return pages, False
    raise ValueError(f"Unsupported file type: {suffix or 'unknown'}")


def check_quote_in_source(
    case_dir: Path,
    doc: str,
    page: int | None,
    quote: str,
) -> tuple[bool, str]:
    """Verify verbatim quote exists in `doc` (on `page` when supplied). Returns (ok, reason)."""
    clean_quote = str(quote or "").strip()
    if not clean_quote:
        return False, "Quote must not be empty."
    if len(clean_quote) > MAX_QUOTE_CHARS:
        return False, f"Quote exceeds {MAX_QUOTE_CHARS} characters."
    try:
        target = resolve_case_path(case_dir, doc)
    except ValueError as exc:
        return False, str(exc)
    if not target.is_file():
        return False, f"Source file not found: {doc}"
    try:
        pages, is_scan = extract_source_pages(target)
    except ValueError as exc:
        return False, str(exc)
    if is_scan:
        return False, f"unsupported scan: {doc} has no extractable text."
    norm_quote = normalize_for_match(clean_quote)
    if not norm_quote:
        return False, "Quote must contain searchable text."
    if page is not None:
        try:
            page_num = int(page)
        except (TypeError, ValueError):
            return False, f"Invalid page number: {page!r}"
        matching = [text for p_num, text in pages if p_num == page_num]
        if not matching:
            if len(pages) == 1 and pages[0][0] is None:
                return False, f"Document {doc} is plain text without pages; pass page=null."
            return False, f"Page {page_num} does not exist in {doc}."
        if norm_quote in normalize_for_match(matching[0]):
            return True, ""
        return False, f"Quote not found in {doc} page {page_num}."
    for _, text in pages:
        if norm_quote in normalize_for_match(text):
            return True, ""
    return False, f"Quote not found in {doc}."
