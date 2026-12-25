import pytest

def test_microphone_reentrancy_and_release(monkeypatch):
    from tools import speech

    from tools.data_analysis import WorkspaceDataTools

    def capture(timeout):
        assert "already in use" in speech.listen_microphone()["error"]
        with pytest.raises(RuntimeError, match="already in use"):
            WorkspaceDataTools(None).capture_microphone_speech()
        return {"success": True}

    monkeypatch.setattr(speech, "_capture_utterance", capture)
    assert speech.listen_microphone()["success"]
    assert speech.listen_microphone()["success"]


def test_workspace_filename_ranking_and_confinement(tmp_path):
    from tools.filesystem import AraniFilesystem, WorkspaceViolationError

    fs = AraniFilesystem(tmp_path)
    for name in ("east/quarterly_sales.xlsx", "west/quarterly_sales.csv",
                 ".hidden/quarterly_sales.xlsx", "west/sales.txt"):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.touch()
    found = fs.find_workspace_files("quaterly sales spreadsheet")
    assert found["ambiguous"] and len(found["matches"]) == 2
    assert fs.find_workspace_files("sales spreadsheet", "east")["matches"] == ["east/quarterly_sales.xlsx"]
    with pytest.raises(WorkspaceViolationError):
        fs.find_workspace_files("sales", "..")


def test_mailbox_exact_sender_and_message_identity(monkeypatch, tmp_path):
    from core.connector_sync import _sync_email_replies
    from core.crm.store import CRMStore

    store = CRMStore(tmp_path / "crm.db")
    store.upsert_contact("Sam", email="sam@example.org")
    for key in ("HOST", "USER", "PASSWORD"):
        monkeypatch.setenv("ARANI_IMAP_" + key, "test")
    messages = [
        {"from": "Not Sam <notsam@example.org>", "subject": "ignore"},
        {"from": "Sam <SAM@example.org>", "message_id": "one", "subject": "same"},
        {"from": "sam@example.org", "message_id": "two", "subject": "same"},
    ]
    monkeypatch.setattr("integrations.channels.email_watcher.search_imap_messages",
                        lambda **kwargs: {"ok": True, "messages": messages})
    assert _sync_email_replies(store, True)["pulled"] == 2
    assert _sync_email_replies(store, True)["pulled"] == 0
    assert len(store.list_activities()) == 2


def test_focus_change_prevents_capture(monkeypatch):
    from tools.advanced_desktop_tools import ActiveWindowScreenshot
    from types import SimpleNamespace

    capture = ActiveWindowScreenshot.__new__(ActiveWindowScreenshot)
    capture.window_manager = SimpleNamespace(
        focus_window=lambda title: {"success": True, "title": title, "hwnd": 1},
        get_active_window=lambda: {"success": True, "title": "Editor", "hwnd": 2},
    )
    assert "Focus changed" in capture.capture_window_by_title("Editor")["error"]


def test_cli_delivery_and_callback_routing():
    import arani
    from types import SimpleNamespace
    from integrations.channels.daemon import deliver_cron_result

    receipt = deliver_cron_result("cli", "local", "break\x1b")
    assert receipt.delivered and receipt.text == "break "
    hub = SimpleNamespace(handle_approval_callback=lambda user, text: (user, text))
    assert arani._handle_daemon_channel_message(hub, "telegram_callback", "7", "deny:a") == ("7", "deny:a")


def test_speech_captions_use_source_positions():
    from tools.data_analysis import _as_srt

    rows = '{"start":10,"end":490,"text":"first"}\n{"start":30500,"end":31000,"text":"second"}'
    assert "2\n00:00:30,500 --> 00:00:31,000\nsecond" in _as_srt(rows, 32000)
    with pytest.raises(ValueError):
        _as_srt(rows, 500)


def test_literal_spreadsheet_text(tmp_path):
    from tools.asset_builders import WorkspaceAssetBuilders
    from tools.filesystem import AraniFilesystem
    from zipfile import ZipFile

    builder = WorkspaceAssetBuilders(AraniFilesystem(tmp_path))
    builder.create_xlsx_workbook("raw.xlsx", [{"rows": [["=1+2"]]}], literal_text=True)
    with ZipFile(tmp_path / "raw.xlsx") as archive:
        xml = archive.read("xl/worksheets/sheet1.xml")
        assert b"=1+2" in xml and b"<f>" not in xml
