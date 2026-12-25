from core.languages import (
    detect_language_switch,
    language_code,
    language_instructions,
    whisper_language,
)
from tools.browser_tabs import hosted_console, matches_app, tab_command
from tools.window_snap import at_placement, fitted_placement, placement, window_command


def test_languages_catalog_and_switching():
    assert language_code("es") == "es"
    assert language_code("Spanish") == "es"
    assert language_code("inject; rm -rf /") == "auto"
    assert whisper_language("fr") == "fr"
    assert whisper_language("zh-Hans") == "zh"
    assert detect_language_switch("Please switch to Spanish") == "es"
    assert detect_language_switch("Reply in Tamil") == "ta"
    assert detect_language_switch("Reply in Klingon") is None

    instr = language_instructions("ja")
    assert "Japanese" in instr
    assert "Keep tool names" in instr


def test_window_snap_and_commands():
    work = {"x": 0, "y": 0, "width": 1000, "height": 800}
    left = placement("snap_left", work)
    right = placement("snap_right", work)
    assert left == {"x": 0, "y": 0, "width": 500, "height": 800}
    assert right == {"x": 500, "y": 0, "width": 500, "height": 800}
    assert at_placement({"x": 5, "y": 0, "width": 500, "height": 800}, left) is True

    clamped = fitted_placement("snap_right", work, {"width": 620, "height": 800})
    assert clamped["x"] == 380 and clamped["width"] == 620

    assert window_command("snap Notepad left") == {"action": "snap_left", "target": "notepad"}
    assert window_command("minimize Chrome") == {"action": "minimize_window", "target": "chrome"}


def test_browser_tabs_and_app_check():
    assert tab_command("close other tabs") == {"action": "close_tab", "target": "others"}
    assert tab_command("close chrome last tab") == {"action": "close_tab", "target": "last", "browser": "chrome"}
    assert tab_command("close third tab") == {"action": "close_tab", "target": "index:3"}
    assert tab_command("close tab 5") == {"action": "close_tab", "target": "index:5"}

    assert hosted_console("WindowsTerminal.exe", "Command Prompt") == "cmd"
    assert hosted_console("WindowsTerminal.exe", "Windows PowerShell") == "powershell"
    assert matches_app("chrome", "chrome.exe") is True
    assert matches_app("cmd", "WindowsTerminal.exe", title="Command Prompt") is True
    assert matches_app("cmd", "WindowsTerminal.exe", title="Windows PowerShell") is False
