"""Local-only asset builders for SVG charts/graphics, HTML reports, DOCX, PPTX, and XLSX."""

from __future__ import annotations

from html import escape as html_escape
from io import BytesIO
from pathlib import Path, PurePath
import re
from typing import Any
from xml.sax.saxutils import escape as xml_escape, quoteattr
import zipfile
import math
from tools.artifact_checks import checked_office


def _col_letter(index_1_based: int) -> str:
    result = ""
    n = index_1_based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        result = chr(65 + rem) + result
    return result


class WorkspaceAssetBuilders:
    """Create structured visual, report, and OpenXML document assets in workspace/projects."""

    MAX_ITEMS = 200

    def __init__(self, filesystem, *, visual_review=False):
        self.fs = filesystem
        self.visual_review = visual_review

    def _review(self, path, slides=None):
        if not self.visual_review:
            return {}
        from tools.office_review import review
        result = review(path, slides)
        if result["passed"]:
            return {"visual_review": result}
        return {"status": "needs_review", "verified": False, "visual_review": result,
                "error": f"Saved {path.name}. {result['reason']}. Inspect the file before retrying."}

    def _prepare_target(self, relative_path: str, expected_ext: str, overwrite: bool = False) -> Path:
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise ValueError("relative_path must be a non-empty string.")
        if PurePath(relative_path).suffix.casefold() != expected_ext:
            raise ValueError(f"Output file must have the {expected_ext} extension.")
        target = self.fs._resolve(relative_path)
        if target.exists():
            if target.is_dir():
                raise IsADirectoryError(relative_path)
            if not overwrite:
                raise FileExistsError(
                    f"Target already exists: {relative_path}. Pass overwrite=true or choose a new path."
                )
        target.parent.mkdir(parents=True, exist_ok=True)
        return target

    def create_chart_svg(
        self,
        relative_path: str,
        title: str,
        labels: list[str],
        values: list[float],
        chart_type: str = "bar",
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Generate a clean dark-theme vector SVG chart inside the workspace."""
        target = self._prepare_target(relative_path, ".svg", overwrite=overwrite)
        if not labels or not values or len(labels) != len(values):
            raise ValueError("labels and values must be non-empty lists of equal length.")
        if len(labels) > 40:
            raise ValueError("Chart supports at most 40 data points.")
        nums = [float(v) for v in values]
        kind = (chart_type or "bar").strip().lower()
        if kind not in {"bar", "line"}:
            raise ValueError("chart_type must be 'bar' or 'line'.")

        width, height = 760, 420
        pad_l, pad_r, pad_t, pad_b = 64, 32, 58, 66
        plot_w = width - pad_l - pad_r
        plot_h = height - pad_t - pad_b
        max_val = max(max(nums), 1.0)
        palette = ["#79c0ff", "#d2a8ff", "#3fb950", "#ffa657", "#ff7b72", "#56d4dd"]

        grid_lines = []
        for i in range(5):
            y = pad_t + (plot_h * i / 4.0)
            tick = round(max_val * (1.0 - i / 4.0), 1)
            grid_lines.append(
                f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" '
                f'stroke="#1e2633" stroke-dasharray="3 3" />'
                f'<text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" fill="#7b8494" font-size="11">{tick}</text>'
            )

        shapes = []
        x_labels = []
        step = plot_w / len(nums)

        if kind == "bar":
            bar_w = max(14.0, min(52.0, step * 0.58))
            for idx, (lbl, val) in enumerate(zip(labels, nums)):
                bar_h = max(2.0, (max(0.0, val) / max_val) * plot_h)
                x = pad_l + idx * step + (step - bar_w) / 2.0
                y = pad_t + plot_h - bar_h
                color = palette[idx % len(palette)]
                shapes.append(
                    f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" '
                    f'rx="5" fill="{color}" fill-opacity="0.88" />'
                    f'<text x="{x + bar_w / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle" '
                    f'fill="#e6edf3" font-size="11">{val:g}</text>'
                )
                x_labels.append(
                    f'<text x="{x + bar_w / 2:.1f}" y="{height - pad_b + 20}" text-anchor="middle" '
                    f'fill="#b3becb" font-size="11">{xml_escape(str(lbl)[:16])}</text>'
                )
        else:
            pts = []
            for idx, (lbl, val) in enumerate(zip(labels, nums)):
                x = pad_l + (idx + 0.5) * step
                y = pad_t + plot_h - (max(0.0, val) / max_val) * plot_h
                pts.append((x, y, lbl, val))
            poly = " ".join(f"{x:.1f},{y:.1f}" for x, y, _, _ in pts)
            shapes.append(
                f'<polyline fill="none" stroke="#79c0ff" stroke-width="2.5" '
                f'stroke-linecap="round" stroke-linejoin="round" points="{poly}" />'
            )
            for x, y, lbl, val in pts:
                shapes.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="#d2a8ff" stroke="#0b0e14" stroke-width="1.5" />'
                    f'<text x="{x:.1f}" y="{y - 9:.1f}" text-anchor="middle" fill="#e6edf3" font-size="11">{val:g}</text>'
                )
                x_labels.append(
                    f'<text x="{x:.1f}" y="{height - pad_b + 20}" text-anchor="middle" '
                    f'fill="#b3becb" font-size="11">{xml_escape(str(lbl)[:16])}</text>'
                )

        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}" style="background:#0b0e14;font-family:Segoe UI,sans-serif">\n'
            f'  <rect width="100%" height="100%" rx="10" fill="#0b0e14" stroke="#1e2633" />\n'
            f'  <text x="{pad_l}" y="34" fill="#e6edf3" font-size="17" font-weight="700">{xml_escape(title)}</text>\n'
            f'  {"".join(grid_lines)}\n'
            f'  {"".join(shapes)}\n'
            f'  {"".join(x_labels)}\n'
            f'</svg>\n'
        )
        target.write_text(svg, encoding="utf-8")
        return {
            "status": "success",
            "path": relative_path,
            "format": "svg",
            "points": len(nums),
            "bytes": target.stat().st_size,
        }

    def create_html_report(
        self,
        relative_path: str,
        title: str,
        sections: list[dict[str, Any]],
        subtitle: str = "",
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Generate a clean, self-contained HTML report asset with zero external network dependencies."""
        target = self._prepare_target(relative_path, ".html", overwrite=overwrite)
        if not isinstance(sections, list) or not sections:
            raise ValueError("sections must be a non-empty list of {heading, body, bullets?} objects.")

        rendered_sections = []
        for sec in sections[: self.MAX_ITEMS]:
            if not isinstance(sec, dict):
                continue
            heading = html_escape(str(sec.get("heading") or "Section"))
            body = html_escape(str(sec.get("body") or "")).replace("\n", "<br/>")
            bullets = sec.get("bullets") or []
            bullet_html = ""
            if isinstance(bullets, list) and bullets:
                items = "".join(f"<li>{html_escape(str(b))}</li>" for b in bullets[:100])
                bullet_html = f"<ul>{items}</ul>"
            rendered_sections.append(
                f"<section class='card'><h2>{heading}</h2><p>{body}</p>{bullet_html}</section>"
            )

        html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{html_escape(title)}</title>
<style>
  body {{ margin:0; padding:36px 20px; background:#0b0e14; color:#e6edf3; font-family:'Segoe UI',system-ui,sans-serif; line-height:1.6; }}
  .wrap {{ max-width:880px; margin:0 auto; }}
  header {{ margin-bottom:24px; padding-bottom:16px; border-bottom:1px solid #1e2633; }}
  h1 {{ margin:0; font-size:28px; color:#79c0ff; }}
  .sub {{ margin:6px 0 0; color:#7b8494; font-size:14px; }}
  .card {{ margin-bottom:16px; padding:18px 20px; border:1px solid #2c3748; border-radius:10px; background:#141a23; }}
  .card h2 {{ margin:0 0 10px; font-size:17px; color:#d2a8ff; }}
  .card p {{ margin:0; color:#b3becb; }}
  ul {{ margin:10px 0 0; padding-left:20px; color:#e6edf3; }}
  li {{ margin:4px 0; }}
</style>
</head>
<body>
<div class="wrap">
  <header><h1>{html_escape(title)}</h1>{f'<p class="sub">{html_escape(subtitle)}</p>' if subtitle else ''}</header>
  {''.join(rendered_sections)}
</div>
</body>
</html>
"""
        target.write_text(html, encoding="utf-8")
        return {
            "status": "success",
            "path": relative_path,
            "format": "html",
            "sections": len(rendered_sections),
            "bytes": target.stat().st_size,
        }

    def create_docx_document(
        self,
        relative_path: str,
        title: str,
        paragraphs: list[str],
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Create a valid OpenXML DOCX file from scratch using stdlib ZIP/XML."""
        target = self._prepare_target(relative_path, ".docx", overwrite=overwrite)
        if not isinstance(paragraphs, list) or not paragraphs:
            raise ValueError("paragraphs must be a non-empty list of strings.")

        if len(paragraphs) > self.MAX_ITEMS or not all(isinstance(t, str) and t.strip() for t in paragraphs):
            raise ValueError("Provide up to 200 nonempty paragraphs")
        p_xml = [
            f'<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:keepNext/><w:spacing w:after="240"/></w:pPr>'
            f'<w:r><w:rPr><w:b/><w:sz w:val="32"/></w:rPr>'
            f'<w:t xml:space="preserve">{xml_escape(str(title))}</w:t></w:r></w:p>'
        ]
        for text in paragraphs[: self.MAX_ITEMS]:
            heading = bool(re.fullmatch(r"\d+[.)]\s+[^.!?]{1,75}", text))
            keep = "<w:keepNext/>" if heading else ("<w:keepLines/>" if len(text) <= 360 else "")
            style = '<w:rPr><w:b/><w:color w:val="164D63"/><w:sz w:val="26"/></w:rPr>' if heading else ""
            p_xml.append(
                f'<w:p><w:pPr>{keep}<w:widowControl/><w:spacing w:after="120"/></w:pPr>'
                f'<w:r>{style}<w:t xml:space="preserve">{xml_escape(str(text))}</w:t></w:r></w:p>'
            )

        document_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body>{"".join(p_xml)}<w:sectPr/></w:body></w:document>'
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>'
        )
        rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            '</Relationships>'
        )

        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels)
            zf.writestr("word/document.xml", document_xml)
        with checked_office(target, overwrite) as draft:
            draft.write_bytes(buf.getvalue())
        return {
            "status": "success",
            "path": relative_path,
            "format": "docx",
            "paragraphs": len(paragraphs[: self.MAX_ITEMS]) + 1,
            "bytes": target.stat().st_size,
            **self._review(target),
        }

    def create_pptx_presentation(
        self,
        relative_path: str,
        slides: list[dict[str, Any]],
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Create a PPTX using the structured generator and save it in the workspace."""
        target = self._prepare_target(relative_path, ".pptx", overwrite=overwrite)
        if not isinstance(slides, list) or not slides:
            raise ValueError("slides must be a non-empty list of {title, bullets} objects.")
        if len(slides) > 50:
            raise ValueError("Maximum 50 slides per presentation")
        slide_list = slides

        from tools.document_generation_tools import PowerPointGenerator

        normalized_slides: list[dict[str, Any]] = []
        for idx, slide in enumerate(slide_list, start=1):
            if not isinstance(slide, dict) or not isinstance(slide.get("title"), str) or not slide["title"].strip():
                raise ValueError(f"Slide {idx} needs a title")
            s_title = slide["title"].strip()
            raw_bullets = slide.get("bullets") or slide.get("content") or slide.get("subtitle") or []
            if isinstance(raw_bullets, str):
                raw_bullets = [b.strip() for b in raw_bullets.splitlines() if b.strip()]
            if not isinstance(raw_bullets, list) or not all(isinstance(b, str) and b.strip() for b in raw_bullets):
                raise ValueError(f"Slide {idx} needs a list of nonempty points")
            bullets = [b.strip() for b in raw_bullets]
            chart = slide.get("chart")
            if chart is not None and (not isinstance(chart, dict) or bullets or not chart.get("categories")):
                raise ValueError("Use a separate chart slide with categories and series")
            # Keep related points together without squeezing an entire outline onto one slide.
            from tools.document_design import paginate_points, point_lines
            groups = paginate_points(bullets)
            pages = len(groups)
            if len(normalized_slides) + pages > 50:
                raise ValueError("Maximum 50 slides after splitting dense content")
            for page in range(pages):
                normalized_slides.append({
                    "chart": chart,
                    "kind": "title" if idx == 1 and len(bullets) <= 1 and (not bullets or point_lines(bullets[0]) <= 3) else "content",
                    "title": s_title if not page else f"{s_title} ({page + 1}/{pages})",
                    "bullets": groups[page],
                })

        generator = PowerPointGenerator(filesystem=self.fs)
        created = generator.create_presentation(
            title=normalized_slides[0]["title"],
            relative_path=relative_path,
            overwrite=overwrite,
        )
        if not created.get("success"):
            raise RuntimeError(created.get("error", "Could not create presentation."))

        for slide in normalized_slides:
            if slide["chart"] is not None:
                chart = slide["chart"]
                result = generator.add_chart_slide(slide["title"], chart.get("type", "column"),
                                                   chart["categories"], chart.get("series"))
            elif slide["kind"] == "title":
                result = generator.add_title_slide(
                    title=slide["title"],
                    subtitle=slide["bullets"][0] if slide["bullets"] else "",
                )
            else:
                result = generator.add_text_slide(
                    title=slide["title"],
                    bullets=slide["bullets"],
                )
            if not result.get("success"):
                raise RuntimeError(result.get("error", "Could not add presentation slide."))

        saved = generator.save_presentation(relative_path=relative_path, overwrite=overwrite)
        if not saved.get("success"):
            raise RuntimeError(saved.get("error", "Could not save presentation."))
        from tools.document_design import inspect_pptx_layout, validate_slide_content

        layout = inspect_pptx_layout(target)
        if layout["slide_count"] != len(normalized_slides):
            raise RuntimeError("Presentation read-back returned an unexpected slide count.")
        findings = validate_slide_content(normalized_slides)["findings"] + layout["findings"]
        review = self._review(target, len(normalized_slides))
        reason = review.get("visual_review", {}).get("reason", "")
        overflow = re.fullmatch(r"Slide (\d+) text exceeds its box", reason)
        if overflow and not findings and len(normalized_slides) < 50:
            index = int(overflow[1]) - 1
            if 0 <= index < len(normalized_slides) and len(normalized_slides[index]["bullets"]) > 1:
                try:
                    repaired = self._split_overflow(target, normalized_slides, index)
                except (OSError, ValueError, RuntimeError):
                    repaired = None
                if repaired:
                    return {**repaired, "path": relative_path, "repair": reason,
                            "extra_slides": repaired["slides"] - len(slide_list)}
        return {
            "status": "needs_review" if findings else "success",
            **({"verified": False} if findings else {}),
            "extra_slides": len(normalized_slides) - len(slide_list),
            "layout_passed": not findings,
            "layout_findings": findings,
            "path": relative_path,
            "format": "pptx",
            "slides": len(normalized_slides),
            "bytes": target.stat().st_size,
            **review,
        }

    def _split_overflow(self, target, slides, index):
        """Try one reflow on a scratch copy. Keep the original if either check fails."""
        from tempfile import TemporaryDirectory
        from tools.filesystem import AraniFilesystem

        slide = slides[index]
        points = slide["bullets"]
        cut = (len(points) + 1) // 2
        split = [{**slide, "bullets": points[:cut]},
                 {**slide, "title": slide["title"] + " (continued)", "bullets": points[cut:]}]
        with TemporaryDirectory(dir=target.parent) as folder:
            builder = WorkspaceAssetBuilders(AraniFilesystem(Path(folder)))
            candidate = Path(folder) / "candidate.pptx"
            result = builder.create_pptx_presentation(
                candidate.name, slides[:index] + split + slides[index + 1:])
            if result["layout_passed"]:
                review = self._review(candidate, result["slides"])
                if review["visual_review"]["passed"]:
                    candidate.replace(target)
                    return {**result, **review}

    def create_xlsx_workbook(
        self,
        relative_path: str,
        sheets: list[dict[str, Any]],
        overwrite: bool = False,
        literal_text: bool = False,
    ) -> dict[str, Any]:
        """Create a valid OpenXML XLSX workbook from scratch using stdlib ZIP/XML."""
        target = self._prepare_target(relative_path, ".xlsx", overwrite=overwrite)
        if not isinstance(sheets, list) or not sheets:
            raise ValueError("sheets must be a non-empty list of {name, rows} objects.")
        if len(sheets) > 20:
            raise ValueError("Maximum 20 sheets")
        sheet_list = sheets

        overrides = [
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        ]
        wb_rels = []
        wb_sheets = []

        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, sheet in enumerate(sheet_list, start=1):
                s_name = re.sub(r'[:\\/?*\[\]]', "_", str((sheet or {}).get("name") or f"Sheet{idx}"))[:31]
                s_name = s_name.strip().strip("'") or f"Sheet{idx}"
                rows = (sheet or {}).get("rows") or []
                if not isinstance(rows, list) or not 1 <= len(rows) <= 5000:
                    raise ValueError("Expected 1 to 5000 rows")
                if not all(isinstance(row, list) and len(row) <= 100 for row in rows):
                    raise ValueError("Each row must be a list with at most 100 cells")
                row_xml = []
                for r_idx, row in enumerate(rows[:5000], start=1):
                    cells_xml = []
                    for c_idx, val in enumerate((row or [])[:100], start=1):
                        ref = f"{_col_letter(c_idx)}{r_idx}"
                        if isinstance(val, float) and not math.isfinite(val):
                            raise ValueError(f"Non-finite number in {ref}")
                        if isinstance(val, (int, float)) and not isinstance(val, bool):
                            cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
                        elif not literal_text and isinstance(val, str) and val.startswith("="):
                            cells_xml.append(f'<c r="{ref}"><f>{xml_escape(val[1:])}</f></c>')
                        else:
                            cells_xml.append(
                                f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(str(val))}</t></is></c>'
                            )
                    row_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

                widths = {}
                for row in rows:
                    for col, value in enumerate(row, 1):
                        length = 12 if isinstance(value, str) and value.startswith("=") else len(str(value)) + 3
                        widths[col] = max(widths.get(col, 10), min(48, length))
                columns = "".join(f'<col min="{col}" max="{col}" width="{width}" customWidth="1"/>'
                                  for col, width in widths.items())
                ws_xml = (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    + (f"<cols>{columns}</cols>" if columns else "")
                    + f'<sheetData>{"".join(row_xml)}</sheetData></worksheet>'
                )
                zf.writestr(f"xl/worksheets/sheet{idx}.xml", ws_xml)
                overrides.append(
                    f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                )
                wb_rels.append(
                    f'<Relationship Id="rId{idx}" '
                    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                    f'Target="worksheets/sheet{idx}.xml"/>'
                )
                wb_sheets.append(f'<sheet name={quoteattr(s_name)} sheetId="{idx}" r:id="rId{idx}"/>')

            content_types = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                f'{"".join(overrides)}</Types>'
            )
            root_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                'Target="xl/workbook.xml"/></Relationships>'
            )
            workbook_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f'<sheets>{"".join(wb_sheets)}</sheets></workbook>'
            )
            workbook_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'{"".join(wb_rels)}</Relationships>'
            )
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", root_rels)
            zf.writestr("xl/workbook.xml", workbook_xml)
            zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels)

        with checked_office(target, overwrite) as draft:
            draft.write_bytes(buf.getvalue())
        return {
            "status": "success",
            "path": relative_path,
            "format": "xlsx",
            "sheets": len(sheet_list),
            "bytes": target.stat().st_size,
            **self._review(target),
        }
