from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from pptx import Presentation

from core.pi_runtime import PiAgentRuntime
from tools.asset_builders import WorkspaceAssetBuilders
from tools.developer_tools import DeveloperTools
from tools.filesystem import AraniFilesystem


def test_small_model_deck(tmp_path):
    def draft(**kwargs):
        assert kwargs["tools"] is None and kwargs["max_tokens"] < 500
        return 'Slide 1:\nTitle | Subtitle: Presentation Name: Launch readiness\nShort headline | Concrete point | Concrete point\n"Test" | "Check rollback" | "Check alerts"'

    runtime = PiAgentRuntime(llm=SimpleNamespace(chat=draft, model_id="local-1.5b"),
                             config={"workspace": {"root": str(tmp_path)}})
    result = runtime.run("Make a 2-slide PPT on launch readiness. Save as launch.pptx")
    assert result["status"] == "completed"
    deck = Presentation(tmp_path / "launch.pptx")
    assert len(deck.slides) == 2
    assert deck.slides[0].shapes[0].text == "Launch readiness"
    assert "Check alerts" in [s.text for s in deck.slides[1].shapes]
    assert runtime.run("Make a 3-slide PPT on launch readiness. Save as other.pptx")["status"] == "incomplete"
    assert not (tmp_path / "other.pptx").exists()


def test_no_text_as_office_or_invalid_python(tmp_path):
    fs = AraniFilesystem(tmp_path)
    for write in (fs.write_file, DeveloperTools(fs).safe_write_file):
        with pytest.raises(ValueError):
            write("fake.pptx", "Markdown")
        with pytest.raises(ValueError):
            write("broken.py", "def missing(")
    assert not (tmp_path / "broken.py").exists()
    assert not (tmp_path / "fake.pptx").exists()


def test_office_roundtrip(tmp_path):
    builder = WorkspaceAssetBuilders(AraniFilesystem(tmp_path))
    builder.create_pptx_presentation("one.pptx", [{"title": "One", "bullets": "One complete thought"}])
    assert Presentation(tmp_path / "one.pptx").slides[0].shapes[1].text == "One complete thought"
    builder.create_docx_document("good.docx", "Plan", ["Test & review"])
    old = (tmp_path / "good.docx").read_bytes()
    with pytest.raises(ValueError):
        builder.create_docx_document("good.docx", "Plan", ["Bad\x00xml"], overwrite=True)
    assert old == (tmp_path / "good.docx").read_bytes()
    sheet = {"name": 'Plan "A"', "rows": [["cost", 5]]}
    builder.create_xlsx_workbook("plan.xlsx", [sheet])
    with ZipFile(tmp_path / "plan.xlsx") as package:
        from xml.etree import ElementTree as ET
        assert ET.fromstring(package.read("xl/workbook.xml")).find(".//{*}sheet").get("name") == sheet["name"]
    with pytest.raises(ValueError):
        builder.create_xlsx_workbook("bad.xlsx", [sheet, sheet])
    assert not (tmp_path / "bad.xlsx").exists()

def test_ui_registers_verified_download(tmp_path, monkeypatch):
    import ui.server as ui
    monkeypatch.setattr(ui, "ROOT", tmp_path)
    monkeypatch.setattr(ui, "WORKSPACE_ROOT", tmp_path / "files")
    (tmp_path / "config.yaml").write_text("agent: {runtime: pi}")
    response = "Title | New users\nSubtitle | Start here\nAction | Create an account\nWhy | Save preferences\nConcrete | Choose the team name"
    model = SimpleNamespace(chat=lambda **kw: response, model_id="local-1.5b")
    monkeypatch.setattr(ui, "AraniLLM", lambda **kw: model)
    dashboard = ui.Dashboard()
    key = dashboard.submit("Create a 2-slide PowerPoint on new users. Save as welcome.pptx")
    dashboard.pool.shutdown(wait=True)
    assert dashboard.tasks[key]["status"] == "completed"
    assert (tmp_path / "files/welcome.pptx").is_file()
    artifacts = dashboard.store.list_artifacts(key)
    assert len(artifacts) == 1
    monkeypatch.setattr(ui, "dashboard", dashboard)
    from starlette.testclient import TestClient
    with TestClient(ui.app, base_url="http://127.0.0.1:8765") as client:
        event = next(e for e in dashboard.tasks[key]["events"] if e["type"] == "artifact_created")
        assert event["artifact_id"] == artifacts[0].artifact_id
        response = client.get("/api/v1/artifacts/" + event["artifact_id"])
        assert response.status_code == 200
        assert response.content == (tmp_path / "files/welcome.pptx").read_bytes()


def test_real_chart_and_missing_values(tmp_path):
    builder = WorkspaceAssetBuilders(AraniFilesystem(tmp_path))
    slide = {"title": "Totals", "chart": {"categories": ["A", "B"], "series": {"Units": [10, 25]}}}
    builder.create_pptx_presentation("chart.pptx", [slide])
    shapes = Presentation(tmp_path / "chart.pptx").slides[0].shapes
    assert next(s.chart for s in shapes if s.has_chart).series[0].values == (10, 25)
    slide["chart"]["series"] = {}
    with pytest.raises(RuntimeError):
        builder.create_pptx_presentation("bad.pptx", [slide])
    assert not (tmp_path / "bad.pptx").exists()

def test_numbered_table_slides():
    from core.verified_tasks import VerifiedTask
    rows = VerifiedTask.slide_rows([
        "| Slide 1 | Title: Launch | Subtitle: Next steps |",
        "| Slide 2 | Title: Test recovery | Subtitle: Prepare a backup |",
        "| Action: Restore a snapshot | Why it matters: Reduce downtime | Concrete example: Run a drill |",
    ])
    assert rows == [["Launch", "Next steps"],
                    ["Test recovery", "Prepare a backup", "Restore a snapshot", "Reduce downtime", "Run a drill"]]


def test_presentation_reflows_dense_outline_and_reads_it_back(tmp_path):
    builder = WorkspaceAssetBuilders(AraniFilesystem(tmp_path))
    points = [f"Observation {i}" for i in range(11)]
    result = builder.create_pptx_presentation("dense.pptx", [{"title": "Evidence", "bullets": points}])
    assert result["layout_passed"] and result["slides"] == 3
    deck = Presentation(tmp_path / "dense.pptx")
    assert [s.text for slide in deck.slides for s in slide.shapes if s.text.startswith("Observation")] == points


def test_reflow_preserves_points_and_allocates_height(tmp_path):
    points = ["Short", *[("Long observation " * 10).strip() for _ in range(4)]]
    result = WorkspaceAssetBuilders(AraniFilesystem(tmp_path)).create_pptx_presentation(
        "reflow.pptx", [{"title": "Review", "bullets": points}])
    assert result["layout_passed"] and result["extra_slides"] > 0
    deck = Presentation(tmp_path / "reflow.pptx")
    bodies = [shape for slide in deck.slides for shape in slide.shapes if shape.text in points]
    assert [shape.text for shape in bodies] == points
    assert bodies[1].height > bodies[0].height


def test_faint_render_requires_review():
    from PIL import Image, ImageDraw
    from tools.office_review import check_pixels
    page = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(page).rectangle((30, 50, 360, 150), fill="#cccccc")
    with pytest.raises(ValueError, match="contrast"):
        check_pixels(page)


@pytest.mark.parametrize("passes", [True, False])
def test_repair_requires_second_render(tmp_path, monkeypatch, passes):
    calls = []
    def review(path, count):
        calls.append(count)
        return {"passed": passes and count == 3, "reason": "Slide 2 text exceeds its box"}
    monkeypatch.setattr("tools.office_review.review", review)
    builder = WorkspaceAssetBuilders(AraniFilesystem(tmp_path), visual_review=True)
    result = builder.create_pptx_presentation("report.pptx", [
        {"title": "Report"}, {"title": "Findings", "bullets": ["Alpha", "Beta"]}])
    assert calls == [2, 3]
    deck = Presentation(tmp_path / "report.pptx")
    assert len(deck.slides) == (3 if passes else 2)
    assert result["status"] == ("success" if passes else "needs_review")
    assert [s.text for slide in deck.slides for s in slide.shapes if s.text in ("Alpha", "Beta")] == ["Alpha", "Beta"]
