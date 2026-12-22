from io import BytesIO
from zipfile import ZipFile

import pytest

from tools.document_editing import StructuredDocumentTools
from tools.filesystem import AraniFilesystem, WorkspaceViolationError


DOC_XML = b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Budget 42</w:t></w:r></w:p></w:body></w:document>'


def make_package(path, entries):
    with ZipFile(path, "w") as archive:
        for name, content in entries.items():
            archive.writestr(name, content)


def make_xlsx(path):
    make_package(path, {
        "xl/workbook.xml": b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Budget" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="worksheet"/></Relationships>',
        "xl/worksheets/sheet1.xml": b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="2"><c r="B2" s="1" t="s"><v>0</v></c></row></sheetData></worksheet>',
        "xl/sharedStrings.xml": b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>42</t></si></sst>',
        "custom/keep.bin": b"preserve this unrelated part",
    })


def test_docx_edit_requires_preview_and_preserves_other_package_parts(tmp_path):
    document = tmp_path / "report.docx"
    make_package(document, {"word/document.xml": DOC_XML, "custom/keep.bin": b"keep"})
    tools = StructuredDocumentTools(AraniFilesystem(tmp_path))

    preview = tools.preview_structured_document_edit("report.docx", "42", "43")
    assert preview["occurrences"] == 1
    assert preview["changed_parts"] == ["word/document.xml"]
    result = tools.safe_write_structured_document_edit(
        "report.docx", "42", "43", preview["expected_current_sha256"]
    )

    assert result["verified"] is True
    assert result["backup"]
    with ZipFile(document) as archive:
        assert b"Budget 43" in archive.read("word/document.xml")
        assert archive.read("custom/keep.bin") == b"keep"


def test_pptx_exact_text_replacement_only_updates_slide_text(tmp_path):
    presentation = tmp_path / "deck.pptx"
    make_package(presentation, {
        "ppt/slides/slide1.xml": b'<p:sld xmlns:p="p" xmlns:a="a"><a:t>Budget 42</a:t></p:sld>',
        "ppt/slides/slide2.xml": b'<p:sld xmlns:p="p" xmlns:a="a"><a:t>Other slide</a:t></p:sld>',
    })
    tools = StructuredDocumentTools(AraniFilesystem(tmp_path))

    preview = tools.preview_structured_document_edit("deck.pptx", "42", "43")
    assert preview["changed_parts"] == ["ppt/slides/slide1.xml"]
    tools.safe_write_structured_document_edit(
        "deck.pptx", "42", "43", preview["expected_current_sha256"]
    )
    with ZipFile(presentation) as archive:
        assert b"Budget 43" in archive.read("ppt/slides/slide1.xml")
        assert b"Other slide" in archive.read("ppt/slides/slide2.xml")


def test_xlsx_replaces_one_shared_string_cell_without_changing_other_references(tmp_path):
    workbook = tmp_path / "budget.xlsx"
    make_xlsx(workbook)
    tools = StructuredDocumentTools(AraniFilesystem(tmp_path))

    preview = tools.preview_structured_document_edit(
        "budget.xlsx", "42", "43", target="Budget!B2"
    )
    tools.safe_write_structured_document_edit(
        "budget.xlsx", "42", "43", preview["expected_current_sha256"], target="Budget!B2"
    )
    with ZipFile(workbook) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml")
        assert b't="inlineStr"' in sheet
        assert b"<t>43</t>" in sheet
        assert b"42" in archive.read("xl/sharedStrings.xml")
        assert archive.read("custom/keep.bin") == b"preserve this unrelated part"


def test_document_write_rejects_stale_preview_and_outside_paths(tmp_path):
    document = tmp_path / "report.docx"
    make_package(document, {"word/document.xml": DOC_XML})
    tools = StructuredDocumentTools(AraniFilesystem(tmp_path))
    preview = tools.preview_structured_document_edit("report.docx", "42", "43")
    document.write_bytes(b"external update")

    with pytest.raises(RuntimeError, match="changed after preview"):
        tools.safe_write_structured_document_edit(
            "report.docx", "42", "43", preview["expected_current_sha256"]
        )
    with pytest.raises(WorkspaceViolationError):
        tools.preview_structured_document_edit("../outside.docx", "42", "43")


def test_document_write_rejects_signed_packages_and_formula_cells(tmp_path):
    signed = tmp_path / "signed.docx"
    make_package(signed, {"word/document.xml": DOC_XML, "_xmlsignatures/sig1.xml": b"sig"})
    tools = StructuredDocumentTools(AraniFilesystem(tmp_path))
    with pytest.raises(ValueError, match="Digitally signed"):
        tools.preview_structured_document_edit("signed.docx", "42", "43")

    workbook = tmp_path / "formula.xlsx"
    make_package(workbook, {
        "xl/workbook.xml": b'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Budget" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="2"><c r="B2"><f>SUM(A1:A2)</f><v>42</v></c></row></sheetData></worksheet>',
    })
    with pytest.raises(ValueError, match="Formula cells"):
        tools.preview_structured_document_edit(
            "formula.xlsx", "42", "43", target="Budget!B2"
        )


def test_document_edit_rejects_xml_entity_declarations(tmp_path):
    document = tmp_path / "unsafe.docx"
    make_package(document, {
        "word/document.xml": b'<!DOCTYPE doc [<!ENTITY x "unsafe">]><w:document xmlns:w="w"><w:t>&x;</w:t></w:document>'
    })
    with pytest.raises(ValueError, match="XML declarations"):
        StructuredDocumentTools(AraniFilesystem(tmp_path)).preview_structured_document_edit(
            "unsafe.docx", "unsafe", "safe"
        )


def test_arani_agent_completes_a_previewed_docx_edit_through_its_normal_loop(tmp_path, monkeypatch):
    import core.agent as agent_module
    from agents.developer_agent import DeveloperAgent
    from core.planner import AraniPlanner
    from tools.project_discovery import ProjectDiscovery

    document = tmp_path / "budget.docx"
    make_package(document, {"word/document.xml": DOC_XML})
    state = {}

    class LoopLLM:
        def __init__(self):
            self.calls = 0

        def generate(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return '{"action":"list_files","arguments":{"relative_path":"."}}'
            if self.calls == 2:
                return '{"action":"extract_docx_text","arguments":{"relative_path":"budget.docx"}}'
            if self.calls == 3:
                return '{"action":"create_development_plan","arguments":{"task":"Change budget from 42 to 43"}}'
            if self.calls == 4:
                return '{"action":"preview_structured_document_edit","arguments":{"relative_path":"budget.docx","old_text":"42","replacement":"43"}}'
            if self.calls == 5:
                fingerprint = state["preview"]["expected_current_sha256"]
                return '{"action":"safe_write_structured_document_edit","arguments":{"relative_path":"budget.docx","old_text":"42","replacement":"43","expected_current_sha256":"' + fingerprint + '"}}'
            if self.calls == 6:
                assert "verified" in kwargs["prompt"].lower() or "Budget 43" in kwargs["prompt"]
                return '{"action":"verify_structured_document_edit","arguments":{"relative_path":"budget.docx","expected_text":"43"}}'
            assert self.calls == 7
            return '{"action":"finish","answer":"The budget document now says 43."}'

    model = LoopLLM()
    config = {
        "workspace": {"root": str(tmp_path)},
        "memory": {"enabled": False},
        "execution": {"pytest_enabled": False, "python_enabled": False},
        "reliability": {"minimum_successful_actions": 1, "block_on_unresolved_failures": True},
    }
    monkeypatch.setattr(agent_module, "AraniLLM", lambda: model)
    monkeypatch.setattr(agent_module.AraniAgent, "_load_config", staticmethod(lambda: config))
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)
    monkeypatch.setattr(ProjectDiscovery, "resolve", lambda self, task: None)

    agent = agent_module.AraniAgent(
        max_steps=7,
        allowed_tools=DeveloperAgent.ALLOWED_TOOLS,
    )
    original_execute = agent.registry.execute

    def capture_preview(name, arguments):
        result = original_execute(name, arguments)
        if name == "preview_structured_document_edit":
            state["preview"] = result
        return result

    agent.registry.execute = capture_preview
    result = agent.run("Change the budget in budget.docx from 42 to 43")

    assert agent.last_task_status == "completed"
    assert "Verification: PASSED" in result
    assert "now says 43" in result
    assert "safe_write_structured_document_edit" in [item["tool"] for item in agent.last_tool_results]
    assert "verify_structured_document_edit" in [item["tool"] for item in agent.last_tool_results]
    with ZipFile(document) as archive:
        assert b"Budget 43" in archive.read("word/document.xml")
