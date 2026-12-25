"""Win32 DPI awareness, multi-monitor enumeration, and virtual-screen mapping.

Uses ctypes only (zero external dependencies) and imports safely off Windows.
Adapted from Open Skydive (MIT).
"""

from __future__ import annotations

import ctypes
import re
import sys
from ctypes import wintypes
from dataclasses import dataclass

# Tag placed in dwExtraInfo so input hooks can distinguish agent vs. user input.
OUR_TAG = 0x05C7D1FE

_DPI_AWARE = False


@dataclass(frozen=True)
class DisplayInfo:
    display_id: int
    x: float
    y: float
    width: float
    height: float
    is_main: bool = False


def ensure_dpi_aware() -> None:
    """Enable per-monitor DPI awareness once so capture and click share pixel space."""
    global _DPI_AWARE
    if _DPI_AWARE or sys.platform != "win32":
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    set_context = getattr(user32, "SetProcessDpiAwarenessContext", None)
    if set_context and set_context(ctypes.c_void_p(-4)):
        _DPI_AWARE = True
        return
    shcore = ctypes.WinDLL("shcore", use_last_error=True)
    per_monitor = 2
    if shcore.SetProcessDpiAwareness(per_monitor) != 0:
        current = ctypes.c_int()
        if shcore.GetProcessDpiAwareness(None, ctypes.byref(current)) != 0 or current.value != per_monitor:
            raise RuntimeError("Per-monitor DPI awareness unavailable.")
    _DPI_AWARE = True


def normalize_absolute(
    x: float,
    y: float,
    left: int,
    top: int,
    width: int,
    height: int,
) -> tuple[int, int]:
    """Map virtual-screen pixels (including negative monitor origins) to 0..65535."""

    def _axis(val: float, origin: int, span: int) -> int:
        if span <= 1:
            return 0
        scaled = round((val - origin) * 65535 / (span - 1))
        return max(0, min(65535, int(scaled)))

    return _axis(x, left, width), _axis(y, top, height)


def _display_number(device: str, fallback: int) -> int:
    m = re.search(r"(\d+)$", device or "")
    return int(m.group(1)) if m else fallback


def list_displays() -> list[DisplayInfo]:
    """Enumerate monitors sorted with the primary display first."""
    if sys.platform != "win32":
        return []
    ensure_dpi_aware()
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    enum_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), enum_proc, wintypes.LPARAM]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL

    found: list[DisplayInfo] = []

    def _collect(hmonitor, _hdc, _rect, _lparam):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            return True
        r = info.rcMonitor
        found.append(
            DisplayInfo(
                display_id=_display_number(info.szDevice, len(found) + 1),
                x=float(r.left),
                y=float(r.top),
                width=float(r.right - r.left),
                height=float(r.bottom - r.top),
                is_main=bool(info.dwFlags & 1),
            )
        )
        return True

    cb = enum_proc(_collect)
    if not user32.EnumDisplayMonitors(None, None, cb, 0):
        raise OSError(ctypes.get_last_error(), "EnumDisplayMonitors failed")
    found.sort(key=lambda d: (not d.is_main, d.x, d.y))
    return found


def cursor_position() -> tuple[float, float]:
    if sys.platform != "win32":
        raise OSError("cursor_position requires Windows.")
    ensure_dpi_aware()
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    pt = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        raise OSError(ctypes.get_last_error(), "GetCursorPos failed")
    return float(pt.x), float(pt.y)


def same_app(opened: str, front: str) -> bool:
    """Loose app-name check to verify an opened window came to the foreground."""
    a = str(opened or "").strip().lower().removesuffix(".exe").removesuffix(".app").strip()
    b = str(front or "").strip().lower().removesuffix(".exe").removesuffix(".app").strip()
    return bool(a and b) and (a in b or b in a)
