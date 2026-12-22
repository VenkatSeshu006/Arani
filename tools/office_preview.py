"""Render trusted Arani samples with native Office. Requires pypdfium2 and Pillow."""
from pathlib import Path
import json
import subprocess
from zipfile import ZipFile
from xml.etree import ElementTree as ET


def render(source, folder):
    import pypdfium2 as pdfium
    source = Path(source).resolve(strict=True)
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    with ZipFile(source) as package:
        for name in package.namelist():
            if name.endswith(".rels") and any(r.get("TargetMode") == "External" for r in ET.fromstring(package.read(name))):
                raise ValueError("External relationships are not eligible for automatic preview")
            if "vbaproject" in name.lower() or "/embeddings/" in name.lower():
                raise ValueError("Embedded content is not eligible for preview")
    target = folder / "preview.pdf"
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                    str(Path(__file__).with_suffix(".ps1")), str(source), str(target)],
                   check=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
    with pdfium.PdfDocument(str(target)) as pdf:
        pages = []
        for i, page in enumerate(pdf, 1):
            image = page.render(scale=1.5).to_pil().convert("RGB")
            image.save(folder / f"page-{i}.png")
            text = page.get_textpage().get_text_range()
            pages.append({"page": i, "size": image.size, "characters": len(text.strip()),
                          "blank": not text.strip() or all(hi-lo < 4 for lo, hi in image.getextrema())})
    (folder / "review.json").write_text(json.dumps(pages, indent=2), encoding="utf-8")
    if not pages or any(p["blank"] for p in pages):
        raise ValueError("Review blank or image-only pages before delivery")
    return pages


if __name__ == "__main__":
    import sys
    print(render(*sys.argv[1:]))
