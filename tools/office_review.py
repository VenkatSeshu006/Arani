"""Render only fresh Arani Office outputs, using an isolated copy and bounded worker."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile


def check_pixels(image):
    from PIL import Image, ImageChops
    frame = image.convert("RGB")
    background = Image.new("RGB", frame.size, frame.getpixel((0, 0)))
    diff = ImageChops.difference(frame, background).convert("L")
    mask = diff.point(lambda v: 255 if v > 32 else 0)
    box = mask.getbbox()
    if not box or mask.histogram()[255] < 500:
        raise ValueError("Rendered page is blank or almost blank")
    if min(box[0], box[1], frame.width-box[2], frame.height-box[3]) < 2:
        raise ValueError("Foreground touches the page edge")
    # A page with only faint foreground is unreadable even when it has enough ink.
    histogram = diff.histogram()
    ink = mask.histogram()[255]
    if sum(histogram[80:]) < ink * 0.02:
        raise ValueError("Rendered foreground has low contrast")
    return {"size": frame.size, "content_bounds": box, "ink_fraction": round(ink / (frame.width * frame.height), 5)}


def render(path):
    import win32com.client
    import pypdfium2 as pdf

    kind = path.suffix.lower()
    app = {".pptx": "PowerPoint", ".docx": "Word", ".xlsx": "Excel"}[kind]
    dest = path.with_suffix(".pdf")
    service = win32com.client.DispatchEx(app + ".Application")
    doc = None
    try:
        if app == "PowerPoint":
            doc = service.Presentations.Open(str(path), True, False, False)
            for slide in doc.Slides:
                for shape in slide.Shapes:
                    if shape.HasTextFrame and shape.TextFrame.HasText:
                        text = shape.TextFrame.TextRange
                        if text.BoundHeight > shape.Height + 2 or text.BoundWidth > shape.Width + 2:
                            raise ValueError(f"Slide {slide.SlideIndex} text exceeds its box")
            doc.SaveAs(str(dest), 32)
        elif app == "Word":
            service.DisplayAlerts = 0
            doc = service.Documents.Open(str(path), False, True, False)
            doc.ExportAsFixedFormat(str(dest), 17)
        else:
            service.DisplayAlerts = False
            doc = service.Workbooks.Open(str(path), 0, True)
            doc.SaveAs(str(path.with_suffix(".htm")), 44)
    finally:
        if doc is not None:
            doc.Close() if app == "PowerPoint" else doc.Close(False)
        if app != "PowerPoint" or service.Presentations.Count == 0:
            service.Quit()
    if app == "Excel":
        from playwright.sync_api import sync_playwright
        from PIL import Image
        from io import BytesIO
        sheets = sorted(path.parent.glob("*/sheet*.htm"))
        if not 1 <= len(sheets) <= 100:
            raise ValueError("No sheets or workbook exceeds review budget")
        checks = []
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(offline=True, java_script_enabled=False, device_scale_factor=2,
                                        viewport={"width": 1280, "height": 800})
                for sheet in sheets:
                    page.goto(sheet.as_uri())
                    if not page.locator("body").inner_text().strip():
                        raise ValueError("Blank sheet")
                    if page.locator("body").evaluate("(b) => b.scrollHeight * b.scrollWidth") > 4000000:
                        raise ValueError("Sheet exceeds pixel budget")
                    with Image.open(BytesIO(page.screenshot(full_page=True))) as image:
                        checks.append(check_pixels(image))
            finally:
                browser.close()
        return checks
    with pdf.PdfDocument(dest) as pages:
        if not 1 <= len(pages) <= 100:
            raise ValueError("Page count outside review budget")
        return [check_pixels(page.render(scale=1.5).to_pil()) for page in pages]


def review(path, slides=None):
    import shutil
    try:
        with tempfile.TemporaryDirectory(prefix="arani-render-") as tmp:
            copy = Path(tmp) / ("review" + path.suffix.lower())
            shutil.copyfile(path, copy)
            proc = subprocess.run([sys.executable, "-I", __file__, str(copy)], timeout=60,
                                  capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode:
                error = proc.stderr.decode(errors="replace").splitlines()
                if error and error[-1].startswith("ValueError: "):
                    raise ValueError(error[-1][12:][:160])
                raise ValueError("Office rendering or page inspection failed")
            pages = json.loads(proc.stdout)
            if slides is not None and len(pages) != slides:
                raise ValueError("Rendered slide count differs from the generated deck")
            return {"passed": True, "pages": len(pages), "measurements": pages}
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {"passed": False, "reason": str(exc)}


if __name__ == "__main__":
    print(json.dumps(render(Path(sys.argv[1]))))
