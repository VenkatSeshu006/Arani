from pptx import Presentation
from pptx.util import Inches

from tools.document_design import THEMES, inspect_pptx_layout, validate_slide_content


def test_theme_tokens_are_complete_and_stable():
    assert {"ink", "paper", "accent", "muted", "font"} <= set(THEMES["arani-modern"])
    assert THEMES["arani-modern"]["font"] == "Segoe UI"


def test_slide_content_diagnostics_are_read_only():
    slides = [{"title": "Dense", "bullets": ["x" * 181 for _ in range(6)]}]
    result = validate_slide_content(slides)
    assert result["passed"] is False
    assert any(item["kind"] == "dense_slide" for item in result["findings"])
    assert sum(item["kind"] == "long_point" for item in result["findings"]) == 6
    assert len(slides[0]["bullets"]) == 6


def test_pptx_layout_inspector_flags_off_canvas_and_overlap(tmp_path):
    path = tmp_path / "layout.pptx"
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    first = slide.shapes.add_textbox(Inches(1), Inches(1), Inches(4), Inches(1))
    first.text = "Text box one"
    second = slide.shapes.add_textbox(Inches(2), Inches(1.2), Inches(4), Inches(1))
    second.text = "Text box two"
    outside = slide.shapes.add_textbox(deck.slide_width - Inches(1), Inches(1), Inches(2), Inches(1))
    outside.text = "Outside"
    deck.save(path)

    result = inspect_pptx_layout(path)
    kinds = {finding["kind"] for finding in result["findings"]}
    assert result["passed"] is False
    assert "off_canvas" in kinds
    assert "text_overlap" in kinds
    assert result["redesign_suggestions"]
    assert path.is_file()
