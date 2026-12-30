"""Resolve installed Windows shortcuts without running their command lines."""
from difflib import SequenceMatcher
from pathlib import Path
import re


def catalog():
    import pythoncom
    pythoncom.CoInitialize()
    try:
        return _scan()
    finally:
        pythoncom.CoUninitialize()


def _scan():
    from win32com.client import Dispatch
    shell = Dispatch("WScript.Shell")
    apps = {}
    for folder in ("Programs", "AllUsersPrograms"):
        base = shell.SpecialFolders(folder)
        if not base:
            continue
        for link in Path(base).rglob("*.lnk"):
            if re.search(r"uninstall|remove|repair|setup", link.stem, re.I):
                continue
            try:
                shortcut = shell.CreateShortcut(str(link))
                path = Path(shortcut.TargetPath)
                if (not shortcut.Arguments and path.is_absolute() and not str(path).startswith("\\\\")
                        and path.suffix.lower() == ".exe" and path.is_file()
                        and path.stem.lower() not in {"cmd", "powershell", "pwsh", "wscript", "cscript", "mshta"}):
                    apps.setdefault(link.stem, set()).add(str(path))
            except (OSError, AttributeError, ValueError):
                continue
            except Exception as exc:
                if type(exc).__name__ != "com_error":
                    raise
    return apps


def matches(query, apps):
    key = query.strip().casefold()
    synonyms = {"code editor": ("visual studio code", "notepad++", "sublime text"),
                "web browser": ("chrome", "firefox", "edge", "brave"),
                "spreadsheet": ("excel", "calc"), "word processor": ("word", "writer"),
                "music player": ("spotify", "vlc"), "video player": ("vlc", "media player")}
    def score(label):
        name = label.casefold()
        if name == key:
            return 100
        if any(token in name for token in synonyms.get(key, ())):
            return 90
        if key in name:
            return 80
        return int(70 * SequenceMatcher(None, key, name).ratio())
    return sorted(((score(label), label, path) for label, paths in apps.items()
                   for path in paths if score(label) >= 48), key=lambda r: (-r[0], r[1]))
