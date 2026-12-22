"""
Advanced Document Generation for Arani.

Creates PPTX presentations and XLSX spreadsheets with full optional support for
`python-pptx` / `openpyxl` AND zero-dependency pure-Python OpenXML fallbacks.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape, quoteattr
import zipfile
from tools.artifact_checks import checked_office

logger = logging.getLogger(__name__)


def _col_letter(index_1_based: int) -> str:
    res = ""
    n = index_1_based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res or "A"


class PowerPointGenerator:
    """Generate PPTX presentations from scratch (python-pptx or stdlib OpenXML fallback)."""

    def __init__(self, filesystem=None):
        self.fs = filesystem
        self.prs = None
        self._slides: list[dict[str, Any]] = []
        self._title: str = "Presentation"
        self._default_output_path: Optional[str] = None
        self._has_pptx = _can_import("pptx")

    def create_presentation(
        self,
        title: str = "Presentation",
        output_path: Optional[str] = None,
        relative_path: Optional[str] = None,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """Create new presentation."""
        try:
            self._title = str(title or "Presentation")
            self._slides = []
            self._default_output_path = output_path or relative_path or self._default_output_path
            if self._has_pptx:
                from pptx import Presentation
                self.prs = Presentation()
                self.prs.slide_width = 12192000
                self.prs.slide_height = 6858000
                self.prs.core_properties.title = title
            else:
                self.prs = {"title": self._title, "slides": self._slides}
            return {"success": True, "title": self._title, "slides": 0}
        except Exception as e:
            logger.error(f"Create presentation failed: {e}")
            return {"success": False, "error": str(e)}

    def _layout(self, title, points, cover=False):
        """Editable widescreen layout with enough space for wrapped text."""
        from pptx.dml.color import RGBColor
        from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
        from pptx.util import Inches, Pt

        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        ink, paper, accent = "132E3A", "F6F8F5", "007D70"
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(ink if cover else paper)

        def label(text, x, y, w, h, size, color, bold=False):
            frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
            frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
            frame.word_wrap = True
            frame.auto_size = MSO_AUTO_SIZE.TEXT_TO_FIT_SHAPE
            frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            frame.text = text
            for para in frame.paragraphs:
                para.font.name = "Segoe UI"
                para.font.size = Pt(size)
                para.font.bold = bold
                para.font.color.rgb = RGBColor.from_string(color)

        if cover:
            label(title, .85, 1.35, 11.55, 2.7, 46, paper, True)
            label(points[0] if points else "", .9, 4.25, 11.45, 1.6, 25, "92E2CF")
        else:
            label(title, .75, .35, 11.85, 1.4, 32, ink, True)
            from tools.document_design import point_lines
            weights = [point_lines(point) + 1 for point in points]
            total = sum(weights)
            top = 1.95
            for i, text in enumerate(points):
                height = 4.8 * weights[i] / total
                label(f"{i+1:02}", .8, top, .75, height, 19, accent, True)
                label(text, 1.75, top, 10.75, height, 24 if len(points) <= 3 and total <= 10 else 19, ink)
                top += height
            label(str(len(self.prs.slides)), 12.1, 6.97, .7, .32, 12, accent)

    def add_title_slide(
        self,
        title: str,
        subtitle: str = "",
        output_path: Optional[str] = None,
        relative_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add title slide to presentation."""
        try:
            if output_path or relative_path:
                self._default_output_path = output_path or relative_path
            if self.prs is None:
                return {"success": False, "error": "No presentation created"}

            if self._has_pptx:
                self._layout(title, [subtitle], cover=True)
                count = len(self.prs.slides)
            else:
                self._slides.append({"kind": "title", "title": title, "bullets": [subtitle] if subtitle else []})
                count = len(self._slides)

            return {"success": True, "slide_number": count, "title": title}
        except Exception as e:
            logger.error(f"Add title slide failed: {e}")
            return {"success": False, "error": str(e)}

    def add_text_slide(
        self,
        title: str,
        content: str = "",
        bullets: Optional[List[str]] = None,
        output_path: Optional[str] = None,
        relative_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add text slide with optional bullet points."""
        try:
            if output_path or relative_path:
                self._default_output_path = output_path or relative_path
            if self.prs is None:
                return {"success": False, "error": "No presentation created"}

            if isinstance(bullets, str):
                bullets = bullets.splitlines()
            items = list(bullets) if bullets else ([content] if content else [])
            if self._has_pptx:
                self._layout(title, items)
                count = len(self.prs.slides)
            else:
                self._slides.append({"kind": "content", "title": title, "bullets": items})
                count = len(self._slides)

            return {"success": True, "slide_number": count, "title": title}
        except Exception as e:
            logger.error(f"Add text slide failed: {e}")
            return {"success": False, "error": str(e)}

    def add_chart_slide(
        self,
        title: str,
        chart_type: str = "column",
        categories: Optional[List[str]] = None,
        series_data: Optional[Dict[str, List[float]]] = None,
        chart_title: str = "",
        data: Optional[Dict[str, List[float]]] = None,
        output_path: Optional[str] = None,
        relative_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add slide with chart metadata/visual representation."""
        try:
            if output_path or relative_path:
                self._default_output_path = output_path or relative_path
            if self.prs is None:
                return {"success": False, "error": "No presentation created"}

            series = dict(series_data or data or {})
            if not series or not all(isinstance(v, list) and v for v in series.values()):
                raise ValueError("A chart needs actual series values")
            cats = list(categories or [str(i+1) for i in range(len(next(iter(series.values()))))])
            if any(len(values) != len(cats) for values in series.values()):
                raise ValueError("Each series needs one value per category")
            if chart_type not in {"column", "line", "bar", "pie"}:
                raise ValueError("Unsupported chart type")
            if self._has_pptx:
                from pptx.chart.data import CategoryChartData
                from pptx.enum.chart import XL_CHART_TYPE
                from pptx.util import Inches

                chart_type_map = {
                    "bar": XL_CHART_TYPE.BAR_CLUSTERED,
                    "column": XL_CHART_TYPE.COLUMN_CLUSTERED,
                    "line": XL_CHART_TYPE.LINE,
                    "pie": XL_CHART_TYPE.PIE,
                }
                chart_data = CategoryChartData()
                chart_data.categories = cats
                for sname, vals in series.items():
                    chart_data.add_series(sname, vals)
                slide = self.prs.slides.add_slide(self.prs.slide_layouts[5])
                slide.shapes.title.text = title
                chart = slide.shapes.add_chart(
                    chart_type_map.get(chart_type, XL_CHART_TYPE.COLUMN_CLUSTERED),
                    Inches(0.75), Inches(1.5), Inches(11.8), Inches(5),
                    chart_data,
                ).chart
                if chart_title:
                    chart.has_title = True
                    chart.chart_title.text_frame.text = chart_title
                count = len(self.prs.slides)
            else:
                summary_lines = [f"Chart ({chart_type}): {chart_title or title}"]
                for sname, vals in series.items():
                    pairs = ", ".join(f"{c}={v}" for c, v in zip(cats, vals))
                    summary_lines.append(f"{sname}: {pairs}")
                self._slides.append({"kind": "chart", "title": title, "bullets": summary_lines})
                count = len(self._slides)

            return {"success": True, "slide_number": count, "chart_type": chart_type}
        except Exception as e:
            logger.error(f"Add chart slide failed: {e}")
            return {"success": False, "error": str(e)}

    def save_presentation(
        self,
        output_path: Optional[str] = None,
        relative_path: Optional[str] = None,
        overwrite: bool = True,
    ) -> Dict[str, Any]:
        """Save presentation to PPTX file (workspace-contained when filesystem is configured)."""
        try:
            if self.prs is None:
                return {"success": False, "error": "No presentation created"}

            resolved_out = output_path or relative_path or self._default_output_path or f"{self._title}.pptx"
            if self.fs is not None:
                target = self.fs._resolve(resolved_out)
                target.parent.mkdir(parents=True, exist_ok=True)
            else:
                target = Path(resolved_out)
                if not target.parent.exists():
                    return {"success": False, "error": f"Parent directory does not exist: {target.parent}"}
            with checked_office(target, overwrite) as draft:
                if self._has_pptx:
                    self.prs.save(str(draft))
                    slide_count = len(self.prs.slides)
                else:
                    self._write_minimal_pptx(draft, self._slides or [{"title": self._title, "bullets": []}])
                    slide_count = len(self._slides)

            return {"success": True, "path": str(target), "slides": slide_count}
        except Exception as e:
            logger.error(f"Save presentation failed: {e}")
            return {"success": False, "error": str(e)}

    @staticmethod
    def _rect_shape_xml(
        shape_id: int,
        name: str,
        x: int,
        y: int,
        cx: int,
        cy: int,
        fill_hex: str,
        *,
        geom: str = "rect",
        line_hex: Optional[str] = None,
    ) -> str:
        line_xml = (
            f'<a:ln w="12700"><a:solidFill><a:srgbClr val="{line_hex}"/></a:solidFill></a:ln>'
            if line_hex
            else "<a:ln><a:noFill/></a:ln>"
        )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="{xml_escape(name)}"/>'
            '<p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="{geom}"><a:avLst/></a:prstGeom>'
            f'<a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill>{line_xml}</p:spPr>'
            '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></p:txBody></p:sp>'
        )

    @staticmethod
    def _text_shape_xml(
        shape_id: int,
        name: str,
        x: int,
        y: int,
        cx: int,
        cy: int,
        paragraphs: list[tuple[str, int, str, bool, str]],
        *,
        anchor: str = "t",
        bullet: bool = False,
    ) -> str:
        """Build a DrawingML text box; each paragraph is (text, font_sz_hundredths, color_hex, bold, align)."""
        p_xml = []
        for text, sz, color_hex, bold, align in paragraphs:
            b_attr = ' b="1"' if bold else ""
            bu_xml = '<a:buFont typeface="Segoe UI"/><a:buChar char="▸"/>' if bullet and text else "<a:buNone/>"
            ppr_attrs = f' algn="{align}"'
            if bullet and text:
                ppr_attrs += ' marL="342900" indent="-228600"'
            p_xml.append(
                f'<a:p><a:pPr{ppr_attrs}><a:spcBef><a:spcPts val="600"/></a:spcBef>{bu_xml}</a:pPr>'
                f'<a:r><a:rPr lang="en-US" sz="{sz}"{b_attr} dirty="0">'
                f'<a:solidFill><a:srgbClr val="{color_hex}"/></a:solidFill>'
                '<a:latin typeface="Segoe UI"/></a:rPr>'
                f'<a:t>{xml_escape(text)}</a:t></a:r>'
                f'<a:endParaRPr lang="en-US" sz="{sz}"/></a:p>'
            )
        return (
            f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="{xml_escape(name)}"/>'
            '<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
            f'<p:txBody><a:bodyPr wrap="square" anchor="{anchor}" lIns="91440" tIns="45720" rIns="91440" bIns="45720"/>'
            f'<a:lstStyle/>{"".join(p_xml)}</p:txBody></p:sp>'
        )

    @classmethod
    def _build_slide_xml(cls, slide: dict[str, Any], index: int, total: int) -> str:
        title = str(slide.get("title") or "Presentation")
        bullets = [str(b) for b in (slide.get("bullets") or []) if str(b).strip()]
        is_title_slide = slide.get("kind") == "title" or (index == 1 and len(bullets) <= 1)

        if is_title_slide:
            bg_hex = "0F172A"
            shapes = [
                # Left cyan/indigo accent strip
                cls._rect_shape_xml(2, "AccentBar", 0, 0, 182880, 6858000, "38BDF8"),
                # Decorative dark-slate card behind title
                cls._rect_shape_xml(3, "HeroCard", 731520, 1371600, 10728960, 4114800, "1E293B", geom="roundRect", line_hex="334155"),
                # Top accent pill inside card
                cls._rect_shape_xml(4, "TopAccent", 1188720, 1828800, 1371600, 73152, "6366F1"),
                # Title text
                cls._text_shape_xml(
                    5,
                    "Title",
                    1188720,
                    2103120,
                    9814560,
                    1828800,
                    [(title, 4400, "F8FAFC", True, "l")],
                    anchor="ctr",
                ),
            ]
            subtitle_text = bullets[0] if bullets else "Generated by Arani • Local AI"
            shapes.append(
                cls._text_shape_xml(
                    6,
                    "Subtitle",
                    1188720,
                    3931920,
                    9814560,
                    914400,
                    [(subtitle_text, 2000, "94A3B8", False, "l")],
                    anchor="t",
                )
            )
            shapes.append(
                cls._text_shape_xml(
                    7,
                    "Footer",
                    1188720,
                    6126480,
                    9814560,
                    365760,
                    [(f"Arani Presentation  •  Slide {index} of {total}", 1100, "64748B", False, "l")],
                )
            )
        else:
            bg_hex = "F8FAFC"
            shapes = [
                # Top navy header band
                cls._rect_shape_xml(2, "HeaderBand", 0, 0, 12192000, 1188720, "0F172A"),
                # Thin cyan accent line under header
                cls._rect_shape_xml(3, "HeaderAccent", 0, 1188720, 12192000, 54864, "38BDF8"),
                # Slide title
                cls._text_shape_xml(
                    4,
                    "SlideTitle",
                    640080,
                    182880,
                    10911840,
                    822960,
                    [(title, 2800, "F8FAFC", True, "l")],
                    anchor="ctr",
                ),
                # Main content card
                cls._rect_shape_xml(5, "ContentCard", 640080, 1554480, 10911840, 4572000, "FFFFFF", geom="roundRect", line_hex="E2E8F0"),
                # Body bullets/text
                cls._text_shape_xml(
                    6,
                    "BodyText",
                    914400,
                    1828800,
                    10363200,
                    4023360,
                    [(b, 1800, "1E293B", False, "l") for b in (bullets or [title])],
                    anchor="t",
                    bullet=len(bullets) > 1,
                ),
                # Footer
                cls._text_shape_xml(
                    7,
                    "Footer",
                    640080,
                    6309360,
                    10911840,
                    365760,
                    [(f"Arani Presentation  •  Slide {index} of {total}", 1000, "94A3B8", False, "r")],
                ),
            ]

        return (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
            'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            f'<p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="{bg_hex}"/></a:solidFill>'
            '<a:effectLst/></p:bgPr></p:bg><p:spTree>'
            '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'{"".join(shapes)}</p:spTree></p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
        )

    @classmethod
    def _write_minimal_pptx(cls, target: Path, slides: list[dict[str, Any]]) -> None:
        buf = BytesIO()
        total = len(slides)
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            slide_overrides = "".join(
                f'<Override PartName="/ppt/slides/slide{i}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
                for i in range(1, total + 1)
            )
            zf.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
                '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
                '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>'
                '<Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
                '<Override PartName="/ppt/presProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"/>'
                '<Override PartName="/ppt/viewProps.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"/>'
                '<Override PartName="/ppt/tableStyles.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"/>'
                f"{slide_overrides}</Types>",
            )
            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>'
                "</Relationships>",
            )
            sld_ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{5 + i}"/>' for i in range(1, total + 1))
            zf.writestr(
                "ppt/presentation.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
                f'<p:sldIdLst>{sld_ids}</p:sldIdLst>'
                '<p:sldSz cx="12192000" cy="6858000"/>'
                '<p:notesSz cx="6858000" cy="9144000"/>'
                '<p:defaultTextStyle/></p:presentation>',
            )
            slide_rels = "".join(
                f'<Relationship Id="rId{5 + i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
                for i in range(1, total + 1)
            )
            zf.writestr(
                "ppt/_rels/presentation.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps" Target="presProps.xml"/>'
                '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/viewProps" Target="viewProps.xml"/>'
                '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles" Target="tableStyles.xml"/>'
                '<Relationship Id="rId5" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>'
                f"{slide_rels}</Relationships>",
            )
            zf.writestr(
                "ppt/presProps.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:presentationPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"/>',
            )
            zf.writestr(
                "ppt/viewProps.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:viewPr xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:normalViewPr><p:restoredLeft sz="15620"/><p:restoredTop sz="94660"/></p:normalViewPr></p:viewPr>',
            )
            zf.writestr(
                "ppt/tableStyles.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<a:tblStyleLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>',
            )
            zf.writestr(
                "ppt/theme/theme1.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Arani Modern">'
                '<a:themeElements><a:clrScheme name="Arani">'
                '<a:dk1><a:srgbClr val="0F172A"/></a:dk1><a:lt1><a:srgbClr val="F8FAFC"/></a:lt1>'
                '<a:dk2><a:srgbClr val="1E293B"/></a:dk2><a:lt2><a:srgbClr val="E2E8F0"/></a:lt2>'
                '<a:accent1><a:srgbClr val="6366F1"/></a:accent1><a:accent2><a:srgbClr val="38BDF8"/></a:accent2>'
                '<a:accent3><a:srgbClr val="10B981"/></a:accent3><a:accent4><a:srgbClr val="F59E0B"/></a:accent4>'
                '<a:accent5><a:srgbClr val="EC4899"/></a:accent5><a:accent6><a:srgbClr val="8B5CF6"/></a:accent6>'
                '<a:hlink><a:srgbClr val="38BDF8"/></a:hlink><a:folHlink><a:srgbClr val="6366F1"/></a:folHlink>'
                '</a:clrScheme>'
                '<a:fontScheme name="Arani"><a:majorFont><a:latin typeface="Segoe UI"/><a:ea typeface=""/><a:cs typeface=""/></a:majorFont>'
                '<a:minorFont><a:latin typeface="Segoe UI"/><a:ea typeface=""/><a:cs typeface=""/></a:minorFont></a:fontScheme>'
                '<a:fmtScheme name="Arani"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
                '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>'
                '<a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
                '<a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>'
                '<a:ln w="28575"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>'
                '<a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle>'
                '<a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>'
                '<a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
                '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>'
                '</a:fmtScheme></a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>',
            )
            zf.writestr(
                "ppt/slideMasters/slideMaster1.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                '<p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr val="bg1"/></p:bgRef></p:bg>'
                '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr></p:spTree></p:cSld>'
                '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6"/>'
                '<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>'
                '<p:txStyles><p:titleStyle/><p:bodyStyle/><p:otherStyle/></p:txStyles></p:sldMaster>',
            )
            zf.writestr(
                "ppt/slideMasters/_rels/slideMaster1.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>'
                '</Relationships>',
            )
            zf.writestr(
                "ppt/slideLayouts/slideLayout1.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
                'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank" preserve="1">'
                '<p:cSld name="Blank"><p:spTree>'
                '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
                '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
                '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>',
            )
            zf.writestr(
                "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>'
                '</Relationships>',
            )
            for idx, slide in enumerate(slides, 1):
                zf.writestr(
                    f"ppt/slides/slide{idx}.xml",
                    cls._build_slide_xml(slide, idx, total),
                )
                zf.writestr(
                    f"ppt/slides/_rels/slide{idx}.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
                    '</Relationships>',
                )
        target.write_bytes(buf.getvalue())


class ExcelGenerator:
    """Generate XLSX spreadsheets with formulas and formatting (openpyxl or stdlib OpenXML fallback)."""

    def __init__(self, filesystem=None):
        self.fs = filesystem
        self.wb = None
        self._sheets: dict[str, dict[tuple[int, int], Any]] = {}
        self._formats: dict[str, dict[str, Any]] = {}
        self._default_output_path: Optional[str] = None
        self._has_openpyxl = _can_import("openpyxl")

    def create_workbook(
        self,
        output_path: Optional[str] = None,
        relative_path: Optional[str] = None,
        overwrite: bool = False,
    ) -> Dict[str, Any]:
        """Create new workbook."""
        try:
            self._sheets = {}
            self._formats = {}
            self._default_output_path = output_path or relative_path or self._default_output_path
            if self._has_openpyxl:
                from openpyxl import Workbook
                self.wb = Workbook()
                self.wb.remove(self.wb.active)
            else:
                self.wb = self._sheets
            return {"success": True}
        except Exception as e:
            logger.error(f"Create workbook failed: {e}")
            return {"success": False, "error": str(e)}

    def add_sheet(self, sheet_name: str = "Sheet1") -> Dict[str, Any]:
        """Add sheet to workbook."""
        try:
            if self.wb is None:
                return {"success": False, "error": "No workbook created"}
            if self._has_openpyxl:
                self.wb.create_sheet(sheet_name)
                count = len(self.wb.sheetnames)
            else:
                self._sheets.setdefault(sheet_name, {})
                count = len(self._sheets)
            return {"success": True, "sheet_name": sheet_name, "sheets": count}
        except Exception as e:
            logger.error(f"Add sheet failed: {e}")
            return {"success": False, "error": str(e)}

    def add_data(
        self,
        sheet_name: str = "Sheet1",
        data: Optional[List[List[Any]]] = None,
        start_row: int = 1,
        start_col: int = 1,
        rows: Optional[List[List[Any]]] = None,
    ) -> Dict[str, Any]:
        """Add 2D data grid to sheet."""
        try:
            if self.wb is None:
                return {"success": False, "error": "No workbook created"}
            grid_data = data if data is not None else (rows or [])
            if self._has_openpyxl:
                if sheet_name not in self.wb.sheetnames:
                    return {"success": False, "error": f"Sheet '{sheet_name}' not found"}
                ws = self.wb[sheet_name]
                for r_off, row in enumerate(grid_data):
                    for c_off, val in enumerate(row):
                        ws.cell(row=start_row + r_off, column=start_col + c_off, value=val)
            else:
                if sheet_name not in self._sheets:
                    return {"success": False, "error": f"Sheet '{sheet_name}' not found"}
                grid = self._sheets[sheet_name]
                for r_off, row in enumerate(grid_data):
                    for c_off, val in enumerate(row):
                        grid[(start_row + r_off, start_col + c_off)] = val
            return {"success": True, "sheet_name": sheet_name, "rows": len(grid_data)}
        except Exception as e:
            logger.error(f"Add data failed: {e}")
            return {"success": False, "error": str(e)}

    def add_formula(self, sheet_name: str, cell: str, formula: str) -> Dict[str, Any]:
        """Add formula to a cell (e.g. =SUM(A1:A10))."""
        try:
            if self.wb is None:
                return {"success": False, "error": "No workbook created"}
            if self._has_openpyxl:
                if sheet_name not in self.wb.sheetnames:
                    return {"success": False, "error": f"Sheet '{sheet_name}' not found"}
                self.wb[sheet_name][cell] = formula
            else:
                if sheet_name not in self._sheets:
                    return {"success": False, "error": f"Sheet '{sheet_name}' not found"}
                col_str = "".join(ch for ch in cell if ch.isalpha()).upper()
                row_str = "".join(ch for ch in cell if ch.isdigit())
                col_idx = 0
                for ch in col_str:
                    col_idx = col_idx * 26 + (ord(ch) - 64)
                self._sheets[sheet_name][(int(row_str or 1), col_idx or 1)] = formula
            return {"success": True, "cell": cell, "formula": formula}
        except Exception as e:
            logger.error(f"Add formula failed: {e}")
            return {"success": False, "error": str(e)}

    def format_cells(
        self,
        sheet_name: str,
        range_str: Optional[str] = None,
        bold: bool = False,
        font_size: int = 11,
        font_color: str = "000000",
        bg_color: Optional[str] = None,
        cell_range: Optional[str] = None,
        formatting: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Format cell range."""
        try:
            if self.wb is None:
                return {"success": False, "error": "No workbook created"}
            target_range = range_str or cell_range or "A1"
            fmt = dict(formatting or {})
            bold = bool(fmt.get("bold", bold))
            font_size = int(fmt.get("font_size", font_size))
            font_color = str(fmt.get("font_color", font_color))
            bg_color = fmt.get("bg_color", bg_color)
            if self._has_openpyxl:
                from openpyxl.styles import Font, PatternFill
                if sheet_name not in self.wb.sheetnames:
                    return {"success": False, "error": f"Sheet '{sheet_name}' not found"}
                ws = self.wb[sheet_name]
                font = Font(bold=bold, size=font_size, color=font_color)
                fill = PatternFill(start_color=bg_color, end_color=bg_color, fill_type="solid") if bg_color else None
                cells = ws[target_range]
                if isinstance(cells, tuple):
                    for row in cells:
                        for cell in row:
                            cell.font = font
                            if fill:
                                cell.fill = fill
                else:
                    cells.font = font
                    if fill:
                        cells.fill = fill
            else:
                if sheet_name not in self._sheets:
                    return {"success": False, "error": f"Sheet '{sheet_name}' not found"}
                self._formats[f"{sheet_name}:{target_range}"] = {
                    "bold": bold,
                    "font_size": font_size,
                    "font_color": font_color,
                    "bg_color": bg_color,
                }
            return {"success": True, "range": target_range}
        except Exception as e:
            logger.error(f"Format cells failed: {e}")
            return {"success": False, "error": str(e)}

    def save_workbook(
        self,
        output_path: Optional[str] = None,
        relative_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Save workbook to XLSX file (workspace-contained when filesystem is configured)."""
        try:
            if self.wb is None:
                return {"success": False, "error": "No workbook created"}

            resolved_out = output_path or relative_path or self._default_output_path or "workbook.xlsx"
            if self.fs is not None:
                target = self.fs._resolve(resolved_out)
                target.parent.mkdir(parents=True, exist_ok=True)
            else:
                target = Path(resolved_out)
                if not target.parent.exists():
                    return {"success": False, "error": f"Parent directory does not exist: {target.parent}"}
            with checked_office(target) as draft:
                if self._has_openpyxl:
                    self.wb.save(str(draft))
                    sheet_count = len(self.wb.sheetnames)
                else:
                    sheets = self._sheets or {"Sheet1": {}}
                    self._write_minimal_xlsx(draft, sheets)
                    sheet_count = len(sheets)

            return {"success": True, "path": str(target), "sheets": sheet_count}
        except Exception as e:
            logger.error(f"Save workbook failed: {e}")
            return {"success": False, "error": str(e)}

    @staticmethod
    def _write_minimal_xlsx(target: Path, sheets: dict[str, dict[tuple[int, int], Any]]) -> None:
        buf = BytesIO()
        names = list(sheets.keys())
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            overrides = "".join(
                f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                for i in range(1, len(names) + 1)
            )
            zf.writestr(
                "[Content_Types].xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                f"{overrides}</Types>",
            )
            zf.writestr(
                "_rels/.rels",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                "</Relationships>",
            )
            sheets_xml = "".join(
                f'<sheet name={quoteattr(name[:31])} sheetId="{i}" r:id="rId{i}"/>'
                for i, name in enumerate(names, 1)
            )
            zf.writestr(
                "xl/workbook.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f"<sheets>{sheets_xml}</sheets></workbook>",
            )
            rels_xml = "".join(
                f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                for i in range(1, len(names) + 1)
            )
            zf.writestr(
                "xl/_rels/workbook.xml.rels",
                f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels_xml}</Relationships>',
            )
            for idx, name in enumerate(names, 1):
                grid = sheets[name]
                rows_map: dict[int, list[tuple[int, Any]]] = {}
                for (r, c), v in sorted(grid.items()):
                    rows_map.setdefault(r, []).append((c, v))
                rows_xml = []
                for r, cols in sorted(rows_map.items()):
                    cells = []
                    for c, v in sorted(cols):
                        ref = f"{_col_letter(c)}{r}"
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            cells.append(f'<c r="{ref}"><v>{v}</v></c>')
                        elif isinstance(v, str) and v.startswith("="):
                            cells.append(f'<c r="{ref}"><f>{xml_escape(v[1:])}</f></c>')
                        else:
                            cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{xml_escape(str(v))}</t></is></c>')
                    rows_xml.append(f'<row r="{r}">{"".join(cells)}</row>')
                zf.writestr(
                    f"xl/worksheets/sheet{idx}.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    f'<sheetData>{"".join(rows_xml)}</sheetData></worksheet>',
                )
        target.write_bytes(buf.getvalue())


def get_document_generation_tools(filesystem=None):
    """Return document generation tools for registration."""
    ppt_gen = PowerPointGenerator(filesystem=filesystem)
    excel_gen = ExcelGenerator(filesystem=filesystem)

    return {
        "create_presentation": {
            "function": ppt_gen.create_presentation,
            "description": "Create a new PowerPoint presentation.",
        },
        "add_title_slide": {
            "function": ppt_gen.add_title_slide,
            "description": "Add title slide to presentation.",
        },
        "add_text_slide": {
            "function": ppt_gen.add_text_slide,
            "description": "Add text slide with optional bullets.",
        },
        "add_chart_slide": {
            "function": ppt_gen.add_chart_slide,
            "description": "Add slide with chart (bar, line, pie, column).",
        },
        "save_presentation": {
            "function": ppt_gen.save_presentation,
            "description": "Save presentation to PPTX file.",
        },
        "create_workbook": {
            "function": excel_gen.create_workbook,
            "description": "Create a new Excel workbook.",
        },
        "add_sheet": {
            "function": excel_gen.add_sheet,
            "description": "Add sheet to workbook.",
        },
        "add_data": {
            "function": excel_gen.add_data,
            "description": "Add data to sheet.",
        },
        "add_formula": {
            "function": excel_gen.add_formula,
            "description": "Add formula to cell (e.g., =SUM(A1:A10)).",
        },
        "format_cells": {
            "function": excel_gen.format_cells,
            "description": "Format cell range (font, color, bold).",
        },
        "save_workbook": {
            "function": excel_gen.save_workbook,
            "description": "Save workbook to XLSX file.",
        },
    }


def _can_import(module_name: str) -> bool:
    """Check if module can be imported."""
    try:
        __import__(module_name)
        return True
    except ImportError:
        return False
