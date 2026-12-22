"""Checks shared by Arani's text and Office writers."""
from contextlib import contextmanager
from pathlib import Path
import os
from tempfile import NamedTemporaryFile, TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def check_text(target, content):
    suffix = target.suffix.lower()
    if suffix in {".pptx", ".ppt", ".docx", ".doc", ".xlsx", ".xls", ".pdf"}:
        raise ValueError(f"{suffix} requires a document generator. Plain text would corrupt the file.")
    if suffix == ".py":
        try:
            compile(content, target.name, "exec", dont_inherit=True)
        except SyntaxError as exc:
            raise ValueError(f"Invalid Python on line {exc.lineno}: {exc.msg}") from exc


@contextmanager
def checked_office(target, overwrite=True):
    """Validate a temporary output before publishing. Preserve any previous version on failure."""
    with NamedTemporaryFile(dir=target.parent, suffix=target.suffix, delete=False) as f:
        draft = Path(f.name)
    try:
        yield draft
        suffix = target.suffix.lower()
        with ZipFile(draft) as package:
            for name in package.namelist():
                if name.endswith((".xml", ".rels")):
                    try:
                        ET.fromstring(package.read(name))
                    except ET.ParseError as exc:
                        raise ValueError(f"Invalid Office XML in {name}: {exc}") from exc
            if suffix == ".docx":
                doc = ET.fromstring(package.read("word/document.xml"))
                if not any((t.text or "").strip() for t in doc.iterfind(".//{*}t")):
                    raise ValueError("Empty Word document")
            elif suffix == ".xlsx":
                book = ET.fromstring(package.read("xl/workbook.xml"))
                sheets = book.findall(".//{*}sheet")
                names = [s.attrib["name"].casefold() for s in sheets]
                if not names or len(set(names)) != len(names):
                    raise ValueError("Workbook needs unique sheet names")
            elif suffix == ".pptx":
                from importlib.util import find_spec
                if find_spec("pptx"):
                    from pptx import Presentation
                    deck = Presentation(str(draft))
                    if not deck.slides or any(not len(s.shapes) for s in deck.slides):
                        raise ValueError("Presentation contains no slides or an empty slide")
                elif not any(n.startswith("ppt/slides/slide") for n in package.namelist()):
                    raise ValueError("Missing slide parts")
            else:
                raise ValueError("Unsupported Office extension")
        if suffix in {".docx", ".pptx"} and os.getenv("ARANI_OFFICE_REVIEW") == "1":
            from tools.office_preview import render
            with TemporaryDirectory(prefix="arani-review-") as folder:
                try:
                    pages = render(draft, Path(folder) / "preview")
                except Exception as exc:
                    raise ValueError(f"Office preview failed: {exc}") from exc
                if suffix == ".pptx":
                    with ZipFile(draft) as package:
                        slides = ET.fromstring(package.read("ppt/presentation.xml"))
                    if len(pages) != len(slides.findall(".//{*}sldId")):
                        raise ValueError("Rendered page count differs from slide count")
        if overwrite:
            draft.replace(target)
        else:
            try:
                target.hardlink_to(draft)
            except PermissionError:
                if target.exists():
                    raise FileExistsError(f"{target} already exists")
                draft.replace(target)
    finally:
        draft.unlink(missing_ok=True)
