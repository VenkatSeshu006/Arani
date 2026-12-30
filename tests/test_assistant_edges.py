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


def test_exact_window_and_no_false_resize(monkeypatch):
    import sys
    from types import SimpleNamespace
    from tools.advanced_desktop_tools import WindowManager
    from core.loop_detector import LoopDetector

    a = SimpleNamespace(title="Editor", width=10, height=10, resizeTo=lambda w, h: None)
    b = SimpleNamespace(title="Editor notes")
    manager = WindowManager.__new__(WindowManager)
    manager.backend = "pygetwindow"
    monkeypatch.setitem(sys.modules, "pygetwindow", SimpleNamespace(getWindowsWithTitle=lambda title: [b, a]))
    assert manager._prefer_exact([a, b], "EDITOR") == [a]
    assert not manager.resize_window(800, 600, "Editor")["success"]
    detector = LoopDetector()
    for _ in range(3):
        detector.record("lookup", {"key": "a"}, result="one")
        detector.record("lookup", {"key": "b"}, result="two")
    assert detector.should_block("lookup", {"key": "a"})


@pytest.mark.parametrize("request_text,tool", [
    ("Find my spreadsheet in the workspace", "find_workspace_files"),
    ("Buscar archivo trimestral", "find_workspace_files"),
    ("Trouver le fichier de ventes", "find_workspace_files"),
    ("Meri file dhundo", "find_workspace_files"),
    ("Can I meet the deadline?", "preview_work_capacity"),
    ("Trim the interview.mp4", "edit_video"),
    ("Add subtitles to demo.mov", "caption_video"),
])
def test_intent_stays_in_small_tool_budget(request_text, tool):
    from core.agent import _select_prompt_tools
    catalog = [{"name": f"other_{i}", "description": request_text} for i in range(50)]
    catalog[:4] = [{"name": n} for n in ("list_files", "read_file", "run_python", "web_search")]
    catalog.append({"name": tool})
    selected = _select_prompt_tools(catalog, request_text, max_tools=4)
    assert selected[0]["name"] == tool and len(selected) == 4


def test_model_cannot_turn_list_request_into_calendar_write(tmp_path):
    from core.pi_runtime import PiAgentRuntime
    from tools.registry import ToolRegistry

    called = []
    registry = ToolRegistry()
    registry.register(name="manage_scheduled_task", description="Schedule",
                      function=lambda operation: called.append(operation))
    replies = iter(['{"action":"manage_scheduled_task","arguments":{"operation":"create"}}', "Done."])
    class Model:
        def chat(self, **kwargs):
            return next(replies, "Done.")
    PiAgentRuntime(llm=Model(), arani_root=tmp_path, registry=registry).run("List my scheduled tasks")
    assert not called


def test_monitor_placement_verifies_bounds_without_touching_desktop(monkeypatch):
    import sys
    from types import SimpleNamespace
    from tools import advanced_desktop_tools as desktop
    from core.frontdoor import _handle_windows_desktop_command

    bounds = []
    native = SimpleNamespace(GetWindowText=lambda hwnd: "Editor", IsIconic=lambda hwnd: False,
                             GetWindowPlacement=lambda hwnd: (0, 1),
                             MoveWindow=lambda hwnd, x, y, w, h, repaint: bounds.append((x,y,x+w,y+h)),
                             GetWindowRect=lambda hwnd: bounds[-1])
    screens = [{"Flags": 0, "Monitor": (-1280,0,0,800), "Work": (-1280,0,0,760)},
               {"Flags": 1, "Monitor": (0,0,1920,1080), "Work": (0,0,1920,1040)}]
    api = SimpleNamespace(EnumDisplayMonitors=lambda: [(0,), (1,)], GetMonitorInfo=screens.__getitem__)
    monkeypatch.setattr(desktop, "os", SimpleNamespace(name="nt"))
    monkeypatch.setitem(sys.modules, "win32api", api)
    monkeypatch.setitem(sys.modules, "win32gui", native)
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(SW_MAXIMIZE=3))
    monkeypatch.setattr(desktop.WindowManager, "_find_win32_windows", lambda self, title: [(9, "Editor")])
    assert _handle_windows_desktop_command("snap Editor to the right on monitor 2")["status"] == "completed"
    assert bounds == [(-640, 0, 0, 760)]
    assert _handle_windows_desktop_command("move Editor to monitor 3")["status"] == "needs_review"
    assert len(bounds) == 1


def test_open_reuses_one_owner_and_refuses_ambiguous_match(monkeypatch):
    import sys
    from types import SimpleNamespace
    from tools import advanced_desktop_tools as desktop

    focused = []
    hits = [(7, "Notes")]
    monkeypatch.setattr(desktop, "os", SimpleNamespace(name="nt"))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        IsIconic=lambda hwnd: False, SetForegroundWindow=focused.append,
        GetForegroundWindow=lambda: focused[-1]))
    monkeypatch.setattr(desktop.WindowManager, "_find_win32_windows", lambda self, title: hits)
    monkeypatch.setattr(desktop.WindowManager, "_window_owner", lambda self, hwnd: "notepad.exe")
    launcher = desktop.ApplicationLauncher()
    monkeypatch.setattr(launcher, "launch_application", lambda name: {"launched": name})
    assert launcher.open_or_focus("notepad")["reused"]
    hits.append((8, "Draft"))
    assert launcher.open_or_focus("notepad")["matches"] == ["Notes", "Draft"]
    assert focused == [7]
    hits.clear()
    assert launcher.open_or_focus("notepad") == {"launched": "notepad"}


def test_system_status_missing_sensors_and_zero_values():
    from tools.system_status import describe_status
    data = {"disk_free_gib": 0, "disk_total_gib": 100}
    assert describe_status(data) == "Disk 0 of 100 GiB free"
    data.update(cpu_percent=0, battery_percent=0, plugged_in=False)
    summary = describe_status(data)
    assert "CPU 0%" in summary and "Battery 0%" in summary and "On battery" in summary
