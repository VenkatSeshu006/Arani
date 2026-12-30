"""
Advanced Desktop Automation Tools for Arani

Extends Phase 9 with:
- Active window screenshots
- Window management (focus, minimize, maximize, resize)
- Application launching and process control
- Visual element recognition (AI-assisted)
"""

import os
import shutil
import time
import subprocess
import logging
from typing import Dict, List, Any, Optional, Tuple
from pathlib import Path

logger = logging.getLogger(__name__)


class WindowManager:
    """Manage application windows (focus, minimize, maximize, etc.)"""
    
    def __init__(self):
        """Initialize window manager."""
        self.backend = self._detect_backend()
    
    def _detect_backend(self) -> str:
        """Detect available window management backend."""
        if os.name == "posix" and os.getenv("DISPLAY") and shutil.which("xdotool"):
            return "xdotool"
        try:
            if os.name == "nt":
                import win32gui
                return "win32gui"
        except ImportError:
            pass
        try:
            import pygetwindow
            return "pygetwindow"
        except ImportError:
            pass
        
        raise ImportError(
            "No window management backend available. Install: pip install pygetwindow pywin32"
        )
    
    def get_active_window(self) -> Dict[str, Any]:
        """Get active window information."""
        try:
            if self.backend == "pygetwindow":
                return self._get_active_pygetwindow()
            elif self.backend == "win32gui":
                return self._get_active_win32gui()
            return {"success": False, "error": "Active window lookup unavailable for this backend"}
        except Exception as e:
            logger.error(f"Get active window failed: {e}")
            return {"success": False, "error": str(e)}
    
    def _get_active_pygetwindow(self) -> Dict[str, Any]:
        """Get active window using pygetwindow."""
        import pygetwindow
        
        try:
            window = pygetwindow.getActiveWindow()
            if window:
                return {
                    "success": True,
                    "title": window.title,
                    "x": window.left,
                    "y": window.top,
                    "width": window.width,
                    "height": window.height,
                    "isActive": True
                }
        except Exception as e:
            logger.error(f"pygetwindow error: {e}")
        
        return {"success": False, "error": "No active window"}
    
    def _get_active_win32gui(self) -> Dict[str, Any]:
        """Get active window using win32gui."""
        import win32gui
        import win32con
        
        try:
            hwnd = win32gui.GetForegroundWindow()
            if hwnd:
                title = win32gui.GetWindowText(hwnd)
                rect = win32gui.GetWindowRect(hwnd)
                x, y, x2, y2 = rect
                
                return {
                    "success": True,
                    "title": title,
                    "x": x,
                    "y": y,
                    "width": x2 - x,
                    "height": y2 - y,
                    "isActive": True,
                    "hwnd": hwnd
                }
        except Exception as e:
            logger.error(f"win32gui error: {e}")
        
        return {"success": False, "error": "No active window"}
    
    @staticmethod
    def _window_owner(hwnd):
        import win32api
        import win32process
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if pid == os.getpid():
            return None
        try:
            handle = win32api.OpenProcess(0x1000, False, pid)
            try:
                return os.path.basename(win32process.GetModuleFileNameEx(handle, 0)).casefold()
            finally:
                handle.Close()
        except win32api.error:
            return ""

    @classmethod
    def _find_win32_windows(cls, title: str) -> List[Tuple[int, str]]:
        import win32gui

        needle = title.strip().casefold()
        exe = _WINDOWS_APP_ALIASES.get(needle, needle if needle.endswith(".exe") else "")
        by_name, by_owner = [], []

        def callback(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            label = win32gui.GetWindowText(hwnd).strip()
            if not label or label.casefold() == "arani":
                return
            owner = cls._window_owner(hwnd)
            if owner is None:
                return
            if exe and owner == exe:
                by_owner.append((hwnd, label))
            elif needle in label.casefold() and (not exe.endswith(".exe") or not owner or needle == label.casefold()):
                by_name.append((hwnd, label))

        if needle:
            win32gui.EnumWindows(callback, None)
        return cls._prefer_exact(by_owner or by_name, title)

    def place_window(self, title: str, position: str, monitor: int | None = None):
        """Move one uniquely identified window inside a monitor's usable work area."""
        if os.name != "nt":
            return {"success": False, "error": "Window placement requires Windows."}
        try:
            import win32api
            import win32gui
            import win32con
            matches = self._find_win32_windows(title)
            if len(matches) != 1:
                return {"success": False, "error": "Specify a unique open window.",
                        "matches": [label for _, label in matches[:10]]}
            hwnd, label = matches[0]
            if monitor is None:
                info = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd, 2))
            else:
                screens = [win32api.GetMonitorInfo(item[0]) for item in win32api.EnumDisplayMonitors()]
                screens.sort(key=lambda screen: (not (screen["Flags"] & 1), screen["Monitor"]))
                if not 1 <= monitor <= len(screens):
                    return {"success": False, "error": f"Choose monitor 1 through {len(screens)}."}
                info = screens[monitor - 1]
            x, y, right, bottom = info["Work"]
            if position not in {"left", "right", "center"}:
                raise ValueError("Choose left, right or center.")
            if win32gui.GetWindowText(hwnd).strip() != label:
                raise ValueError("The target window changed.")
            if win32gui.IsIconic(hwnd) or win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_MAXIMIZE:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            width, height = right - x, bottom - y
            if position == "center":
                a, b, c, d = win32gui.GetWindowRect(hwnd)
                width, height = min(width, c-a), min(height, d-b)
                x, y = (x+right-width)//2, (y+bottom-height)//2
            elif position == "left":
                width //= 2
            else:
                x += width // 2
                width = right - x
            win32gui.MoveWindow(hwnd, x, y, width, height, True)
            if not self._verified(lambda: win32gui.GetWindowRect(hwnd) == (x, y, x+width, y+height)):
                return {"success": False, "error": "The application did not accept the requested placement."}
            return {"success": True, "title": label, "position": position, "bounds": [x, y, width, height]}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    @staticmethod
    def _prefer_exact(matches, title):
        def name(item):
            if isinstance(item, tuple):
                return item[1]
            return item.get("title", "") if isinstance(item, dict) else item.title
        return [w for w in matches if (name(w) or "").casefold() == title.casefold()] or matches

    @staticmethod
    def _verified(check):
        for _ in range(10):
            if check():
                return True
            time.sleep(.05)
        return False

    def find_window(self, title: str) -> Dict[str, Any]:
        """Find visible windows matching title (case-insensitive substring)."""
        if not title:
            return {"success": False, "error": "title is required"}
        res = self.get_all_windows(title_filter=title, limit=25)
        if not res.get("success"):
            return res
        windows = res.get("windows", [])
        if not windows:
            return {"success": False, "error": f"Window '{title}' not found", "windows": []}
        best = self._prefer_exact(windows, title)
        if len(best) != 1:
            return {"success": False, "error": "Multiple windows match. Specify a more precise title.",
                    "windows": windows, "count": len(windows)}
        return {"success": True, "window": best[0], "windows": windows, "count": len(windows)}

    def focus_window(self, title: Optional[str] = None, window_title: Optional[str] = None) -> Dict[str, Any]:
        """Focus a window by title."""
        target_title = title or window_title
        if not target_title:
            return {"success": False, "error": "title or window_title is required"}
        try:
            if self.backend == "pygetwindow":
                import pygetwindow
                windows = self._prefer_exact(pygetwindow.getWindowsWithTitle(target_title), target_title)
                if windows:
                    if len(windows) > 1:
                        return {"success": False, "error": "Multiple windows match. Specify a more precise title."}
                    if windows[0].isMinimized:
                        windows[0].restore()
                    windows[0].activate()
                    if not self._verified(lambda: windows[0].isActive):
                        return {"success": False, "error": "Windows did not grant focus."}
                    return {"success": True, "title": windows[0].title or target_title}
            elif self.backend == "win32gui":
                import win32gui
                matches = self._prefer_exact(self._find_win32_windows(target_title), target_title)
                if matches:
                    hwnd, matched_title = matches[0]
                    if len(matches) > 1:
                        return {"success": False, "error": "Multiple windows match. Specify a more precise title."}
                    if win32gui.IsIconic(hwnd):
                        win32gui.ShowWindow(hwnd, 9)
                    win32gui.SetForegroundWindow(hwnd)
                    if not self._verified(lambda: win32gui.GetForegroundWindow() == hwnd):
                        return {"success": False, "error": "Windows did not grant focus."}
                    return {"success": True, "title": matched_title, "hwnd": hwnd}
        except Exception as e:
            logger.error(f"Focus window failed: {e}")
            return {"success": False, "error": str(e)}

        return {"success": False, "error": f"Window '{target_title}' not found"}

    def _apply_window_action(self, action_name: str, title: Optional[str] = None, width: Optional[int] = None, height: Optional[int] = None) -> Dict[str, Any]:
        """Shared helper for minimize, maximize, and resize across backends."""
        try:
            if self.backend == "pygetwindow":
                import pygetwindow
                target = None
                if title:
                    matches = self._prefer_exact(pygetwindow.getWindowsWithTitle(title), title)
                    if not matches:
                        return {"success": False, "error": f"Window '{title}' not found"}
                    if len(matches) > 1:
                        return {"success": False, "error": "Multiple windows match. Specify a more precise title."}
                    target = matches[0]
                else:
                    target = pygetwindow.getActiveWindow()
                    if not target:
                        return {"success": False, "error": "No active window"}
                if action_name == "minimize":
                    target.minimize()
                    for _ in range(10):
                        if target.isMinimized:
                            break
                        time.sleep(.05)
                    else:
                        return {"success": False, "error": "Could not verify minimize."}
                    return {"success": True, "title": target.title}
                if action_name == "maximize":
                    target.maximize()
                    for _ in range(10):
                        if target.isMaximized:
                            break
                        time.sleep(.05)
                    else:
                        return {"success": False, "error": "Could not verify maximize."}
                    return {"success": True, "title": target.title}
                target.resizeTo(width, height) if hasattr(target, "resizeTo") else target.resize(width, height)
                if not self._verified(lambda: (target.width, target.height) == (width, height)):
                    return {"success": False, "error": "Window did not reach the requested size."}
                return {"success": True, "title": target.title, "width": width, "height": height}

            if self.backend == "win32gui":
                import win32gui
                import win32con
                if title:
                    matches = self._prefer_exact(self._find_win32_windows(title), title)
                    if not matches:
                        return {"success": False, "error": f"Window '{title}' not found"}
                    if len(matches) > 1:
                        return {"success": False, "error": "Multiple windows match. Specify a more precise title."}
                    hwnd, matched_title = matches[0]
                else:
                    hwnd = win32gui.GetForegroundWindow()
                    if not hwnd:
                        return {"success": False, "error": "No active window"}
                    matched_title = win32gui.GetWindowText(hwnd)
                    if self._window_owner(hwnd) is None or matched_title.casefold() == "arani":
                        return {"success": False, "error": "Select a window outside Arani."}
                if action_name == "minimize":
                    win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
                    if not self._verified(lambda: win32gui.IsIconic(hwnd)):
                        return {"success": False, "error": "Could not verify minimize."}
                    return {"success": True, "title": matched_title, "hwnd": hwnd}
                if action_name == "maximize":
                    win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
                    if not self._verified(lambda: win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_MAXIMIZE):
                        return {"success": False, "error": "Could not verify maximize."}
                    return {"success": True, "title": matched_title, "hwnd": hwnd}
                x, y, _, _ = win32gui.GetWindowRect(hwnd)
                win32gui.MoveWindow(hwnd, x, y, width, height, True)
                if not self._verified(lambda: win32gui.GetWindowRect(hwnd) == (x, y, x+width, y+height)):
                    return {"success": False, "error": "Window did not reach the requested size."}
                return {"success": True, "title": matched_title, "hwnd": hwnd, "width": width, "height": height}
        except Exception as e:
            logger.error(f"{action_name.capitalize()} window failed: {e}")
            return {"success": False, "error": str(e)}
        return {"success": False, "error": "Unsupported backend"}

    def minimize_window(self, title: Optional[str] = None) -> Dict[str, Any]:
        """Minimize a window."""
        return self._apply_window_action("minimize", title=title)

    def maximize_window(self, title: Optional[str] = None) -> Dict[str, Any]:
        """Maximize a window."""
        return self._apply_window_action("maximize", title=title)

    def resize_window(self, width: int, height: int, title: Optional[str] = None) -> Dict[str, Any]:
        """Resize a window."""
        return self._apply_window_action("resize", title=title, width=width, height=height)

    def get_all_windows(self, title_filter: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
        """Get visible open windows, optionally filtered by title substring."""
        try:
            windows = []
            needle = title_filter.casefold() if title_filter else None

            if self.backend == "xdotool":
                def query(*args):
                    return subprocess.run(["xdotool", *args], capture_output=True, text=True,
                                          timeout=3, check=True).stdout.strip()
                for wid in query("search", "--onlyvisible", "--name", ".+").splitlines()[:100]:
                    title = query("getwindowname", wid)
                    if title and (not needle or needle in title.casefold()):
                        geo = dict(line.split("=", 1) for line in query("getwindowgeometry", "--shell", wid).splitlines())
                        windows.append({"title": title, "x": int(geo["X"]), "y": int(geo["Y"]),
                                        "width": int(geo["WIDTH"]), "height": int(geo["HEIGHT"])})
                        if len(windows) >= limit:
                            break
            elif self.backend == "pygetwindow":
                import pygetwindow
                for window in pygetwindow.getAllWindows():
                    wtitle = (window.title or "").strip()
                    if not wtitle or window.width <= 0 or window.height <= 0:
                        continue
                    if needle and needle not in wtitle.casefold():
                        continue
                    windows.append({
                        "title": wtitle,
                        "x": window.left,
                        "y": window.top,
                        "width": window.width,
                        "height": window.height,
                    })
                    if len(windows) >= limit:
                        break
            elif self.backend == "win32gui":
                import win32gui

                def callback(hwnd, _):
                    if len(windows) >= limit:
                        return
                    if win32gui.IsWindowVisible(hwnd):
                        wtitle = (win32gui.GetWindowText(hwnd) or "").strip()
                        if not wtitle:
                            return
                        if needle and needle not in wtitle.casefold():
                            return
                        x, y, x2, y2 = win32gui.GetWindowRect(hwnd)
                        w, h = x2 - x, y2 - y
                        if w <= 0 or h <= 0:
                            return
                        windows.append({
                            "title": wtitle,
                            "x": x,
                            "y": y,
                            "width": w,
                            "height": h,
                            "hwnd": hwnd,
                        })

                win32gui.EnumWindows(callback, None)

            return {
                "success": True,
                "windows": windows,
                "count": len(windows),
            }
        except Exception as e:
            logger.error(f"Get all windows failed: {e}")
            return {"success": False, "error": str(e)}

    def list_windows(self, title_filter: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
        """Alias for get_all_windows."""
        return self.get_all_windows(title_filter=title_filter, limit=limit)


_WINDOWS_APP_ALIASES: Dict[str, str] = {
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "notepad": "notepad.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "powershell": "powershell.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "spotify": "spotify.exe",
    "discord": "discord.exe",
    "vlc": "vlc.exe",
    "outlook": "outlook.exe",
    "microsoft word": "winword.exe",
    "microsoft excel": "excel.exe",
    "microsoft powerpoint": "powerpnt.exe",
    "word": "winword.exe",
    "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
    "snipping tool": "snippingtool.exe",
    "brave": "brave.exe",
    "brave browser": "brave.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe",
    "opera": "opera.exe",
    "vivaldi": "vivaldi.exe",
}


class ApplicationLauncher:
    """Launch and manage applications."""

    _catalog_cache: Optional[Tuple[float, Dict[str, Any]]] = None
    _CATALOG_TTL_SECONDS = 300.0
    
    def __init__(self):
        """Initialize application launcher."""
        self.processes: Dict[str, Any] = {}

    @staticmethod
    def resolve_target(executable_path: str) -> str:
        """Resolve friendly Windows app names (e.g. 'brave browser' -> full path or 'brave.exe')."""
        import os
        import shutil

        raw = str(executable_path or "").strip()
        target = _WINDOWS_APP_ALIASES.get(raw.lower(), raw)
        if os.name == "nt" and target.lower().endswith(".exe") and not shutil.which(target):
            if raw.lower() in _WINDOWS_APP_ALIASES:
                import winreg
                key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{target}"
                for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                    try:
                        with winreg.OpenKey(hive, key) as handle:
                            path = os.path.expandvars(winreg.QueryValueEx(handle, "")[0].strip('"'))
                        if os.path.basename(path).lower() == target.lower() and os.path.isfile(path):
                            return path
                    except OSError:
                        continue
            fallbacks = {
                "spotify.exe": (r"%APPDATA%\Spotify\Spotify.exe",),
                "vlc.exe": (r"%ProgramFiles%\VideoLAN\VLC\vlc.exe",),
                "brave.exe": (
                    r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
                    r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe",
                ),
                "chrome.exe": (
                    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
                    r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
                ),
                "msedge.exe": (
                    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
                    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
                ),
                "firefox.exe": (
                    r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
                    r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
                ),
            }
            for tmpl in fallbacks.get(target.lower(), ()):
                cand = os.path.expandvars(tmpl)
                if os.path.isfile(cand):
                    return cand
        return target
    
    @classmethod
    def _resolve_catalog_app(cls, name: str) -> Tuple[Optional[str], List[str]]:
        """Look up an installed Windows app via Start Menu shortcuts (5-minute cache)."""
        if os.name != "nt":
            return None, []
        now = time.monotonic()
        cached = cls._catalog_cache
        if cached and now - cached[0] < cls._CATALOG_TTL_SECONDS:
            apps = cached[1]
        else:
            try:
                from tools.windows_catalog import catalog
                apps = catalog()
            except Exception:
                return None, []
            cls._catalog_cache = (now, apps)
        from tools.windows_catalog import matches
        choices = matches(name, apps)
        if not choices:
            return None, []
        exact = [row for row in choices if row[0] == 100]
        if len(exact) == 1:
            return exact[0][2], []
        if len(choices) == 1 and choices[0][0] >= 80:
            return choices[0][2], []
        if len(choices) >= 2 and choices[0][0] >= 85 and choices[0][0] - choices[1][0] >= 10:
            return choices[0][2], []
        return None, [row[1] for row in choices[:6]]

    def open_or_focus(self, name: str, *, installed_path=None):
        """Reuse a running app only when its owning executable matches the requested alias or installed shortcut."""
        clean = str(name or "").strip()
        low = clean.casefold()
        if not installed_path and os.name == "nt" and "." not in low and low not in _WINDOWS_APP_ALIASES and not shutil.which(clean):
            found_path, ambiguous = self._resolve_catalog_app(clean)
            if found_path:
                installed_path = found_path
            elif ambiguous:
                return {"success": False, "matches": ambiguous,
                        "error": "Multiple installed apps matched: " + ", ".join(ambiguous)}
        exe = Path(installed_path).name.casefold() if installed_path else _WINDOWS_APP_ALIASES.get(low, "")
        if os.name == "nt" and exe.endswith(".exe"):
            try:
                import win32gui
            except ImportError:
                return self.launch_application(name)
            manager = WindowManager()
            hits = [(hwnd, label) for hwnd, label in manager._find_win32_windows(exe if installed_path else name)
                    if manager._window_owner(hwnd) == exe]
            if len(hits) > 1:
                return {"success": False, "matches": [label for _, label in hits[:10]],
                        "error": "Multiple windows are open. Specify the window title."}
            if hits:
                hwnd, label = hits[0]
                try:
                    if win32gui.IsIconic(hwnd):
                        win32gui.ShowWindow(hwnd, 9)
                    win32gui.SetForegroundWindow(hwnd)
                    if manager._verified(lambda: win32gui.GetForegroundWindow() == hwnd):
                        return {"success": True, "reused": True, "title": label, "path": exe}
                except win32gui.error:
                    pass
                return {"success": False, "error": "Could not verify focus. No second copy launched."}
        result = self.launch_application(installed_path or name)
        if installed_path and result.get("success"):
            result["window_verified"] = manager._verified(
                lambda: any(manager._window_owner(h) == exe for h, _ in manager._find_win32_windows(exe)))
            if not result["window_verified"]:
                result.update(success=False, error="Process started but its window is unverified.")
        return result

    def launch_application(
        self,
        executable_path: str,
        args: Optional[List[str]] = None,
        wait: bool = False
    ) -> Dict[str, Any]:
        """
        Launch an application.
        
        Args:
            executable_path: Path, command name, or friendly Windows app name
            args: Command line arguments
            wait: Wait for application to exit
            
        Returns:
            {
                "success": bool,
                "pid": int,
                "process": subprocess.Popen
            }
        """
        try:
            target = self.resolve_target(executable_path)
            if os.name == "nt" and target.endswith(":") and not args and hasattr(os, "startfile"):
                os.startfile(target)  # type: ignore[attr-defined]
                return {"success": True, "pid": 0, "path": target}

            resolved = target if Path(target).exists() else shutil.which(target)
            if not resolved:
                return {"success": False, "error": f"Executable not found: {executable_path}"}

            cmd = [resolved] + (args or [])
            
            process = subprocess.Popen(cmd)
            
            self.processes[str(process.pid)] = {
                "pid": process.pid,
                "path": resolved,
                "process": process,
                "started": time.time()
            }
            
            if wait:
                code = process.wait()
            else:
                poll = getattr(process, "poll", None)
                code = poll() if callable(poll) else getattr(process, "returncode", None)
            if code is not None and code != 0:
                return {"success": False, "pid": process.pid, "path": resolved, "exit_code": code,
                        "error": f"Application exited with code {code}."}
            return {
                "success": True,
                "pid": process.pid,
                "path": resolved
            }
        except Exception as e:
            logger.error(f"Launch application failed: {e}")
            return {"success": False, "error": str(e)}
    
    def close_application(self, pid: int, force: bool = False) -> Dict[str, Any]:
        """Close an application by PID."""
        try:
            if str(pid) in self.processes:
                process_info = self.processes[str(pid)]
                process = process_info["process"]
                
                if force:
                    process.kill()
                else:
                    process.terminate()
                
                process.wait(timeout=5)
                del self.processes[str(pid)]
                
                return {"success": True, "pid": pid}
            else:
                # Try to terminate by PID directly
                try:
                    import psutil  # type: ignore
                    try:
                        p = psutil.Process(pid)
                        if force:
                            p.kill()
                        else:
                            p.terminate()
                        return {"success": True, "pid": pid}
                    except psutil.NoSuchProcess:
                        return {"success": False, "error": f"Process {pid} not found"}
                except ImportError:
                    if os.name == "nt":
                        flags = ["/F", "/PID", str(pid)] if force else ["/PID", str(pid)]
                        proc = subprocess.run(
                            ["taskkill", *flags],
                            capture_output=True,
                            text=True,
                            shell=False,
                            check=False,
                        )
                        if proc.returncode == 0:
                            return {"success": True, "pid": pid}
                        return {"success": False, "error": (proc.stderr or proc.stdout or f"Process {pid} not found").strip()}
                    os.kill(pid, 9 if force else 15)
                    return {"success": True, "pid": pid}
        except Exception as e:
            logger.error(f"Close application failed: {e}")
            return {"success": False, "error": str(e)}
    
    def close_application_by_pid(self, pid: int, force: bool = False) -> Dict[str, Any]:
        """Alias for close_application(pid)."""
        return self.close_application(pid=pid, force=force)

    def get_running_processes(self) -> Dict[str, Any]:
        """Get all running processes launched by Arani."""
        try:
            processes = []
            
            for pid_str, info in self.processes.items():
                try:
                    process = info["process"]
                    if process.poll() is None:  # Still running
                        processes.append({
                            "pid": info["pid"],
                            "path": info["path"],
                            "started": info["started"],
                            "status": "running"
                        })
                except Exception:
                    pass
            
            return {
                "success": True,
                "processes": processes,
                "count": len(processes)
            }
        except Exception as e:
            logger.error(f"Get running processes failed: {e}")
            return {"success": False, "error": str(e)}


class ActiveWindowScreenshot:
    """Capture screenshots of specific windows."""
    
    def __init__(self):
        """Initialize active window screenshot."""
        self.window_manager = WindowManager()
    
    def capture_active_window(self, output_path: Optional[str] = None) -> Dict[str, Any]:
        """Capture screenshot of active window."""
        return self._capture(output_path)

    def _capture(self, output_path, expected=None):
        try:
            # Get active window info
            window_info = self.window_manager.get_active_window()
            if not window_info.get("success"):
                return window_info
            
            if expected and (window_info.get("title") != expected.get("title") or
                             (expected.get("hwnd") and window_info.get("hwnd") != expected["hwnd"])):
                return {"success": False, "error": "Focus changed before capture. Select the window again."}

            # Capture region
            from tools.desktop_tools import ScreenshotCapture
            capture = ScreenshotCapture()
            
            region = (
                window_info["x"],
                window_info["y"],
                window_info["width"],
                window_info["height"]
            )
            
            result = capture.capture(output_path=output_path, region=region)
            
            if result.get("success"):
                result["window"] = {
                    "title": window_info.get("title"),
                    "x": window_info["x"],
                    "y": window_info["y"],
                    "width": window_info["width"],
                    "height": window_info["height"]
                }
            
            return result
        except Exception as e:
            logger.error(f"Active window screenshot failed: {e}")
            return {"success": False, "error": str(e)}
    
    def capture_window_by_title(self, title: str, output_path: Optional[str] = None) -> Dict[str, Any]:
        """Capture screenshot of window by title."""
        try:
            focus_result = self.window_manager.focus_window(title)
            if not focus_result.get("success"):
                return focus_result
            time.sleep(0.15)  # Let DWM finish focusing window
            return self._capture(output_path, focus_result)
        except Exception as e:
            logger.error(f"Capture window by title failed: {e}")
            return {"success": False, "error": str(e)}


class VisualElementRecognition:
    """AI-assisted visual element recognition."""
    
    def __init__(self, llm=None):
        """Initialize with optional LLM for visual analysis."""
        self.llm = llm

    def recognize_ui_element(
        self,
        description: str,
        confidence_threshold: float = 0.7,
        image_base64: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Recognize a UI element by natural language description and confidence threshold."""
        if not self.llm:
            return {
                "success": False,
                "error": "No LLM configured for visual element recognition",
                "confidence_threshold": confidence_threshold,
            }
        res = self.find_element_visually(image_base64 or "", description)
        if res.get("success") and res.get("element", {}).get("confidence", 0.0) < confidence_threshold:
            return {"success": False, "error": f"Element below confidence threshold {confidence_threshold}"}
        return res

    def find_element_visually(
        self,
        image_base64: str,
        description: str
    ) -> Dict[str, Any]:
        """
        Find an element visually using AI description.
        
        Args:
            image_base64: Base64 encoded screenshot
            description: Natural language description of element
            
        Returns:
            {
                "success": bool,
                "element": {
                    "description": str,
                    "estimated_location": (x, y),
                    "confidence": float
                }
            }
        """
        if not self.llm:
            return {"success": False, "error": "LLM not available"}
        
        try:
            prompt = f"""
Analyze this screenshot and find: {description}

Provide:
1. Element description
2. Estimated center coordinates (x, y) in pixels
3. Confidence (0-1)

Respond in JSON format:
{{
    "found": true/false,
    "description": "...",
    "x": number,
    "y": number,
    "confidence": number
}}
"""
            
            response = self.llm.generate(
                prompt=prompt,
                system_prompt="You are a visual element recognition expert. Analyze screenshots and locate UI elements.",
                temperature=0.1,
                max_tokens=200
            )
            
            import json
            result = json.loads(response)
            
            if result.get("found"):
                return {
                    "success": True,
                    "element": {
                        "description": result.get("description"),
                        "location": (result.get("x"), result.get("y")),
                        "confidence": result.get("confidence", 0.0)
                    }
                }
            else:
                return {
                    "success": False,
                    "error": f"Element not found: {description}"
                }
        except Exception as e:
            logger.error(f"Visual element recognition failed: {e}")
            return {"success": False, "error": str(e)}


# Public API for tool registration
def get_advanced_desktop_tools():
    """Return advanced desktop automation tools for registration."""
    window_manager = WindowManager()
    app_launcher = ApplicationLauncher()
    active_capture = ActiveWindowScreenshot()
    
    return {
        "get_active_window": {
            "function": window_manager.get_active_window,
            "description": "Get information about the active/focused window.",
        },
        "focus_window": {
            "function": window_manager.focus_window,
            "description": "Focus/activate a window by title.",
        },
        "minimize_window": {
            "function": window_manager.minimize_window,
            "description": "Minimize a window.",
        },
        "maximize_window": {
            "function": window_manager.maximize_window,
            "description": "Maximize a window.",
        },
        "resize_window": {
            "function": window_manager.resize_window,
            "description": "Resize a window to specified dimensions.",
        },
        "get_all_windows": {
            "function": window_manager.get_all_windows,
            "description": "Get list of visible open windows (supports optional title_filter and limit).",
        },
        "list_windows": {
            "function": window_manager.list_windows,
            "description": "List visible open windows (supports optional title_filter and limit).",
        },
        "find_window": {
            "function": window_manager.find_window,
            "description": "Find open windows matching a title substring.",
        },
        "launch_application": {
            "function": app_launcher.launch_application,
            "description": "Launch an application by path.",
        },
        "close_application": {
            "function": app_launcher.close_application,
            "description": "Close an application by PID.",
        },
        "get_running_processes": {
            "function": app_launcher.get_running_processes,
            "description": "Get all running processes launched by Arani.",
        },
        "capture_active_window": {
            "function": active_capture.capture_active_window,
            "description": "Capture screenshot of active window.",
        },
        "capture_window_by_title": {
            "function": active_capture.capture_window_by_title,
            "description": "Capture screenshot of specific window by title.",
        },
    }
