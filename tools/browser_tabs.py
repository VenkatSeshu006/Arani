"""English browser tab command parser and verified foreground app-open checks.

Adapted from Jiwa app/browser-tabs.js & app/open-check.js (MIT).
"""

from __future__ import annotations

import re

_BROWSERS = {"chrome", "edge", "brave", "firefox"}
_EXPECTED_EXES: dict[str, tuple[str, ...]] = {
    "chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "brave": ("brave.exe",),
    "firefox": ("firefox.exe",),
    "notepad": ("notepad.exe",),
    "calculator": ("calculatorapp.exe",),
    "vscode": ("code.exe",),
    "cmd": ("cmd.exe",),
    "powershell": ("powershell.exe", "pwsh.exe"),
    "terminal": ("windowsterminal.exe",),
    "paint": ("mspaint.exe", "paint.exe"),
    "taskmanager": ("taskmgr.exe",),
    "word": ("winword.exe",),
    "excel": ("excel.exe",),
    "powerpoint": ("powerpnt.exe",),
    "slack": ("slack.exe",),
    "spotify": ("spotify.exe",),
    "vlc": ("vlc.exe",),
    "files": ("explorer.exe",),
}

_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}


def tab_command(text: str | None) -> dict[str, str] | None:
    """Parse English tab-closing commands into structured actions."""
    s = re.sub(r"[.!]+$", "", str(text or "").strip().lower())
    if "tab" not in s or not s.startswith("close "):
        return None
    rest = s[6:].removeprefix("the ").removeprefix("my ").strip()
    browser = None
    m_b = re.match(r"^(chrome|edge|brave|firefox|browser)\s+", rest)
    if m_b:
        if m_b.group(1) in _BROWSERS:
            browser = m_b.group(1)
        rest = rest[m_b.end() :].strip()

    def _act(target: str) -> dict[str, str]:
        out = {"action": "close_tab", "target": target}
        if browser:
            out["browser"] = browser
        return out

    if re.fullmatch(r"(?:this |current |active )?tab", rest):
        return _act("current")
    if re.fullmatch(r"(?:all(?: the| my| open)?) tabs", rest):
        return _act("all")
    if re.fullmatch(r"(?:all )?other tabs", rest):
        return _act("others")
    m_side = re.fullmatch(r"tabs (?:to (?:the )?)?(left|right)|(left|right)(?: side)? tabs", rest)
    if m_side:
        return _act(m_side.group(1) or m_side.group(2))
    if rest == "last tab":
        return _act("last")
    m_num = re.fullmatch(r"tab (?:number )?([1-9]\d{0,2})|([1-9]\d{0,2})(?:st|nd|rd|th) tab", rest)
    if m_num:
        return _act(f"index:{m_num.group(1) or m_num.group(2)}")
    m_ord = re.fullmatch(r"(first|second|third|fourth|fifth) tab", rest)
    if m_ord:
        return _act(f"index:{_ORDINALS[m_ord.group(1)]}")
    return None


def hosted_console(exe: str | None, title: str | None) -> str | None:
    """Distinguish cmd vs PowerShell hosted inside Windows Terminal / conhost."""
    if not re.match(r"^(?:windowsterminal|conhost|openconsole)\.exe$", str(exe or ""), re.IGNORECASE):
        return None
    t = str(title or "").strip()
    if re.match(r"^(?:Command Prompt|(?:[a-z]:\\windows\\system32\\)?cmd(?:\.exe)?)$", t, re.IGNORECASE):
        return "cmd"
    if re.match(r"^(?:Windows )?PowerShell", t, re.IGNORECASE):
        return "powershell"
    return None


def matches_app(name: str, exe: str | None, *, title: str | None = None) -> bool:
    """Verify whether the foreground window executable matches the expected app name."""
    key = str(name or "").strip().lower()
    actual = str(exe or "").strip().lower()
    if not key or not actual:
        return False
    want = _EXPECTED_EXES.get(key)
    if want and actual in want:
        return True
    if key in {"cmd", "powershell"} and hosted_console(actual, title) == key:
        return True
    return False
