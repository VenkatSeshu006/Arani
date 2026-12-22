"""Opt-in Windows Office smoke check. Only newly generated fixtures are opened."""
from pathlib import Path
import json
import tempfile

from tools.asset_builders import WorkspaceAssetBuilders
from tools.filesystem import AraniFilesystem


from tools.office_review import check_pixels


def main():
    import win32com.client
    import pypdfium2 as pdf
    from PIL import Image
    root = Path("results/reliability").resolve()
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="office-", dir=root))
    print(folder, flush=True)
    builder = WorkspaceAssetBuilders(AraniFilesystem(str(folder)))
    builder.create_pptx_presentation("review.pptx", [
        {"title": "Service review", "bullets": ["March operations"]},
        {"title": "Reduce delays", "bullets": ["Review queue length each morning.", "Route overdue tickets to the shift lead."]}])
    builder.create_docx_document("review.docx", "Service review", ["Response times improved in March.", "Review queue length each morning."])
    builder.create_xlsx_workbook("review.xlsx", [{"name":"Responses","rows":[["Month","Tickets resolved","Hours saved"],["March",123,14]]}])
    checks = {}
    for app, ext in (("PowerPoint","pptx"),("Word","docx"),("Excel","xlsx")):
        service = win32com.client.DispatchEx(app + ".Application")
        doc = None
        try:
            path = str(folder / ("review." + ext))
            dest = str(folder / (ext + ".pdf"))
            if app == "PowerPoint":
                doc = service.Presentations.Open(path, True, False, False)
                doc.SaveAs(dest, 32)
            elif app == "Word":
                service.DisplayAlerts = 0
                doc = service.Documents.Open(path, False, True, False)
                doc.ExportAsFixedFormat(dest, 17)
            else:
                service.DisplayAlerts = False
                doc = service.Workbooks.Open(path, 0, True)
                if doc.Worksheets(1).Range("B2").Text != "123":
                    raise ValueError("Excel did not display the expected count")
                doc.SaveAs(str(folder / "book.htm"), 44)
        finally:
            if doc is not None:
                doc.Close() if app == "PowerPoint" else doc.Close(False)
            if app != "PowerPoint" or service.Presentations.Count == 0:
                service.Quit()
        if ext == "xlsx":
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                page = browser.new_page(offline=True, java_script_enabled=False, viewport={"width":800,"height":400})
                page.goto(next(folder.glob("book*/sheet001.htm")).as_uri())
                text = page.locator("body").inner_text()
                if "Tickets resolved" not in text or "123" not in text:
                    raise ValueError("Missing Excel export text")
                page.screenshot(path=folder / "excel-html.png")
                browser.close()
            with Image.open(folder / "excel-html.png") as image:
                checks["excel-html"] = check_pixels(image)
            continue
        with pdf.PdfDocument(dest) as pages:
            if len(pages) != (2 if ext == "pptx" else 1):
                raise ValueError("Unexpected page count")
            for num, page in enumerate(pages, 1):
                name = f"{ext}-{num}"
                image = page.render(scale=1.5).to_pil().copy()
                image.save(folder / (name + ".png"))
                checks[name] = check_pixels(image)
                image.thumbnail((500,360))
                image.save(folder / (name + "-preview.png"))
                print(name, checks[name], flush=True)
    (folder / "checks.json").write_text(json.dumps(checks, indent=2))


if __name__ == "__main__":
    main()
