"""Tests for Arani local asset builders, codebase search, and project runners."""

import pytest
from pptx import Presentation

from tools.asset_builders import WorkspaceAssetBuilders
from tools.codebase import CodebaseScanner
from tools.data_analysis import WorkspaceDataTools
from tools.filesystem import AraniFilesystem, WorkspaceViolationError
from tools.project_runner import WorkspaceProjectRunner


def test_svg_and_html_asset_builders_with_roundtrip_and_guards(tmp_path):
    fs = AraniFilesystem(str(tmp_path))
    builders = WorkspaceAssetBuilders(fs)

    svg = builders.create_chart_svg(
        "charts/perf.svg",
        title="Throughput <Test>",
        labels=["A&1", "B"],
        values=[12, 24],
        chart_type="bar",
    )
    assert svg["status"] == "success"
    svg_text = (tmp_path / "charts" / "perf.svg").read_text(encoding="utf-8")
    assert "<svg" in svg_text and "Throughput &lt;Test&gt;" in svg_text

    with pytest.raises(FileExistsError):
        builders.create_chart_svg("charts/perf.svg", "T", ["A"], [1])

    html = builders.create_html_report(
        "reports/summary.html",
        title="Lab <Report>",
        sections=[{"heading": "Overview", "body": "Line 1", "bullets": ["Item <1>"]}],
        subtitle="Local",
    )
    assert html["status"] == "success"
    html_text = (tmp_path / "reports" / "summary.html").read_text(encoding="utf-8")
    assert "Lab &lt;Report&gt;" in html_text
    assert "Item &lt;1&gt;" in html_text

    with pytest.raises(WorkspaceViolationError):
        builders.create_html_report("../escape.html", "Bad", [{"heading": "H", "body": "B"}])


def test_openxml_asset_creation_roundtrips_with_data_tools(tmp_path):
    fs = AraniFilesystem(str(tmp_path))
    builders = WorkspaceAssetBuilders(fs)
    data = WorkspaceDataTools(fs)

    builders.create_docx_document(
        "docs/spec.docx",
        title="Arani Spec",
        paragraphs=["First section body.", "Second section body."],
    )
    docx_read = data.extract_docx_text("docs/spec.docx")
    assert "Arani Spec" in docx_read["text"]
    assert "Second section body." in docx_read["text"]

    builders.create_pptx_presentation(
        "slides/deck.pptx",
        slides=[{"title": "Intro", "bullets": ["Local First", "Verified"]}],
    )
    pptx_read = data.extract_pptx_text("slides/deck.pptx")
    assert pptx_read["slide_count"] == 1
    assert "Intro" in pptx_read["text"]
    assert "Verified" in pptx_read["text"]
    reopened_deck = Presentation(str(tmp_path / "slides" / "deck.pptx"))
    assert len(reopened_deck.slides) == 1
    assert "Verified" in "\n".join(
        shape.text
        for shape in reopened_deck.slides[0].shapes
        if getattr(shape, "has_text_frame", False)
    )

    from tools.document_generation_tools import PowerPointGenerator

    fallback = PowerPointGenerator()
    fallback._has_pptx = False
    assert fallback.create_presentation(title="Fallback verification")["success"]
    assert fallback.add_title_slide(
        title="Fallback verification",
        subtitle="Content survives a round trip",
    )["success"]
    fallback_path = tmp_path / "fallback.pptx"
    assert fallback.save_presentation(output_path=str(fallback_path))["success"]
    assert "Content survives a round trip" in "\n".join(
        shape.text
        for shape in Presentation(str(fallback_path)).slides[0].shapes
        if getattr(shape, "has_text_frame", False)
    )

    builders.create_xlsx_workbook(
        "sheets/metrics.xlsx",
        sheets=[{"name": "Summary", "rows": [["Metric", "Value"], ["Score", 99]]}],
    )
    xlsx_read = data.analyze_xlsx("sheets/metrics.xlsx")
    assert xlsx_read["sheets"][0]["name"] == "Summary"
    assert xlsx_read["sheets"][0]["sample_rows"][0]["Metric"] == "Score"
    assert xlsx_read["sheets"][0]["sample_rows"][0]["Value"] == "99"


def test_codebase_search_and_project_runners(tmp_path):
    fs = AraniFilesystem(str(tmp_path))
    (tmp_path / "proj").mkdir()
    (tmp_path / "proj" / "ok.py").write_text("def hello():\n    return 'ARANI_MARKER'\n", encoding="utf-8")

    search = CodebaseScanner(fs).search_codebase("ARANI_MARKER", "proj")
    assert search["match_count"] == 1
    assert search["matches"][0]["path"] == "ok.py"

    runner = WorkspaceProjectRunner(fs)
    ok_res = runner.check_python_syntax("proj")
    assert ok_res["success"] is True
    assert ok_res["checked_files"] == 1

    (tmp_path / "proj" / "bad.py").write_text("def broken(:\n    pass\n", encoding="utf-8")
    bad_res = runner.check_python_syntax("proj")
    assert bad_res["success"] is False
    assert bad_res["error_count"] == 1

    with pytest.raises(ValueError, match="check must be one of"):
        runner.run_node_check("proj", check="rm -rf /")
