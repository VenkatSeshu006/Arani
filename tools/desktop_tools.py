"""
Desktop Automation Tools for Arani - Phase 9

Provides screenshot capture, mouse control, and keyboard input for UI automation.
Implements the vision loop: capture → analyze → act → verify
"""

import os
import time
import base64
from pathlib import Path
from typing import Optional, Tuple, Dict, Any
import threading
import logging
from contextlib import contextmanager
from collections.abc import Callable, Iterator
from functools import wraps

logger = logging.getLogger(__name__)

_DESKTOP_SESSION_LOCK = threading.RLock()


@contextmanager
def desktop_control_lease(timeout_seconds: float = 30.0) -> Iterator[None]:
    """Serialize actions against the single interactive desktop in this process."""
    if not isinstance(timeout_seconds, (int, float)) or not 0 < timeout_seconds <= 120:
        raise ValueError("Desktop lease timeout must be greater than 0 and at most 120 seconds.")
    if not _DESKTOP_SESSION_LOCK.acquire(timeout=timeout_seconds):
        raise TimeoutError("The interactive desktop is busy with another Arani task.")
    try:
        yield
    finally:
        _DESKTOP_SESSION_LOCK.release()


def _desktop_leased(method: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(method)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with desktop_control_lease():
            return method(*args, **kwargs)

    return wrapped


class ScreenshotCapture:
    """Capture screenshots from screen displays."""
    
    def __init__(self):
        """Initialize screenshot capture with available backend."""
        self.backend = self._detect_backend()
        
    def _detect_backend(self) -> str:
        """Detect available screenshot backend."""
        try:
            import mss
            return "mss"
        except ImportError:
            pass
        
        try:
            from PIL import ImageGrab
            return "pil"
        except ImportError:
            pass
        
        raise ImportError(
            "No screenshot backend available. Install: pip install mss pillow"
        )
    
    @_desktop_leased
    def capture(
        self,
        output_path: Optional[str] = None,
        region: Optional[Tuple[int, int, int, int]] = None,
        monitor: int = 1
    ) -> Dict[str, Any]:
        """
        Capture screenshot from screen.
        
        Args:
            output_path: Where to save screenshot (optional)
            region: (x, y, width, height) region to capture (optional)
            monitor: Monitor number (1-indexed)
            
        Returns:
            {
                "success": bool,
                "path": str,  # File path if saved
                "base64": str,  # Base64 encoded image
                "dimensions": (width, height),
                "monitor": int
            }
        """
        try:
            if self.backend == "mss":
                return self._capture_mss(output_path, region, monitor)
            elif self.backend == "pil":
                return self._capture_pil(output_path, region)
            else:
                return {"success": False, "error": "No screenshot backend"}
        except Exception as e:
            logger.error(f"Screenshot capture failed: {e}")
            return {"success": False, "error": str(e)}
    
    def _capture_mss(
        self,
        output_path: Optional[str],
        region: Optional[Tuple[int, int, int, int]],
        monitor: int
    ) -> Dict[str, Any]:
        """Capture using MSS (faster, works better on Windows)."""
        import mss
        from PIL import Image
        
        with (getattr(mss, "MSS", None) or mss.mss)() as sct:
            if monitor > len(sct.monitors):
                return {"success": False, "error": f"Monitor {monitor} not found"}
            
            monitor_info = sct.monitors[monitor]
            
            if region:
                x, y, w, h = region
                bbox = {
                    "left": x,
                    "top": y,
                    "width": w,
                    "height": h
                }
            else:
                bbox = monitor_info
            
            screenshot = sct.grab(bbox)
            img = Image.frombytes("RGB", screenshot.size, screenshot.rgb)
            
            # Save if requested
            if output_path:
                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                img.save(output_path)
            
            # Encode to base64
            import io
            buffer = io.BytesIO()
            img.save(buffer, format="PNG")
            base64_str = base64.b64encode(buffer.getvalue()).decode()
            
            return {
                "success": True,
                "path": output_path,
                "base64": f"data:image/png;base64,{base64_str}",
                "dimensions": (img.width, img.height),
                "origin": (int(bbox["left"]), int(bbox["top"])),
                "monitor": monitor
            }
    
    def _capture_pil(
        self,
        output_path: Optional[str],
        region: Optional[Tuple[int, int, int, int]]
    ) -> Dict[str, Any]:
        """Capture using PIL ImageGrab (macOS/Windows)."""
        from PIL import ImageGrab
        import io
        
        img = ImageGrab.grab(bbox=region)
        
        # Save if requested
        if output_path:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            img.save(output_path)
        
        # Encode to base64
        buffer = io.BytesIO()
        img.save(buffer, format="PNG")
        base64_str = base64.b64encode(buffer.getvalue()).decode()
        
        return {
            "success": True,
            "path": output_path,
            "base64": f"data:image/png;base64,{base64_str}",
            "dimensions": (img.width, img.height),
            "origin": (region[0], region[1]) if region else (0, 0),
            "monitor": 1
        }


class MouseControl:
    """Control mouse movements and clicks."""
    
    def __init__(self):
        """Initialize mouse control."""
        self.backend = self._detect_backend()
    
    def _detect_backend(self) -> str:
        """Detect available mouse control backend."""
        try:
            import pyautogui
            return "pyautogui"
        except ImportError:
            pass
        
        try:
            import pynput
            return "pynput"
        except ImportError:
            pass
        
        raise ImportError(
            "No mouse control backend available. Install: pip install pyautogui pynput"
        )
    
    @_desktop_leased
    def move(self, x: int, y: int, duration: float = 0.5) -> Dict[str, Any]:
        """
        Move mouse to position.
        
        Args:
            x: X coordinate
            y: Y coordinate
            duration: Time to move in seconds
            
        Returns:
            {"success": bool, "position": (x, y)}
        """
        try:
            if self.backend == "pyautogui":
                import pyautogui
                pyautogui.moveTo(x, y, duration=duration)
            else:
                from pynput.mouse import Controller
                mouse = Controller()
                mouse.position = (x, y)
            
            return {"success": True, "position": (x, y)}
        except Exception as e:
            logger.error(f"Mouse move failed: {e}")
            return {"success": False, "error": str(e)}
    
    @_desktop_leased
    def click(
        self,
        x: int,
        y: int,
        button: str = "left",
        clicks: int = 1,
        interval: float = 0.1
    ) -> Dict[str, Any]:
        """
        Click at position.
        
        Args:
            x: X coordinate
            y: Y coordinate
            button: "left", "right", or "middle"
            clicks: Number of clicks
            interval: Interval between clicks
            
        Returns:
            {"success": bool}
        """
        try:
            if self.backend == "pyautogui":
                import pyautogui
                pyautogui.click(x, y, clicks=clicks, interval=interval, button=button)
            else:
                from pynput.mouse import Controller, Button
                mouse = Controller()
                mouse.position = (x, y)
                
                button_map = {"left": Button.left, "right": Button.right, "middle": Button.middle}
                btn = button_map.get(button, Button.left)
                
                for _ in range(clicks):
                    mouse.press(btn)
                    mouse.release(btn)
                    if _ < clicks - 1:
                        time.sleep(interval)
            
            return {"success": True}
        except Exception as e:
            logger.error(f"Mouse click failed: {e}")
            return {"success": False, "error": str(e)}
    
    @_desktop_leased
    def drag(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        duration: float = 1.0
    ) -> Dict[str, Any]:
        """
        Drag from one position to another.
        
        Args:
            x1, y1: Start coordinates
            x2, y2: End coordinates
            duration: Time to drag in seconds
            
        Returns:
            {"success": bool}
        """
        try:
            if self.backend == "pyautogui":
                import pyautogui
                pyautogui.drag(x2 - x1, y2 - y1, duration=duration)
            else:
                from pynput.mouse import Controller, Button
                mouse = Controller()
                steps = max(int(duration * 60), 1)  # 60 FPS
                
                for i in range(steps + 1):
                    t = i / steps
                    x = int(x1 + (x2 - x1) * t)
                    y = int(y1 + (y2 - y1) * t)
                    mouse.position = (x, y)
                    time.sleep(1 / 60)
            
            return {"success": True}
        except Exception as e:
            logger.error(f"Mouse drag failed: {e}")
            return {"success": False, "error": str(e)}


class KeyboardInput:
    """Control keyboard input."""
    
    def __init__(self):
        """Initialize keyboard control."""
        self.backend = self._detect_backend()
    
    def _detect_backend(self) -> str:
        """Detect available keyboard control backend."""
        try:
            import pyautogui
            return "pyautogui"
        except ImportError:
            pass
        
        try:
            import pynput
            return "pynput"
        except ImportError:
            pass
        
        raise ImportError(
            "No keyboard control backend available. Install: pip install pyautogui pynput"
        )
    
    @_desktop_leased
    def type_text(self, text: str, interval: float = 0.05) -> Dict[str, Any]:
        """
        Type text.
        
        Args:
            text: Text to type
            interval: Delay between keystrokes
            
        Returns:
            {"success": bool}
        """
        try:
            if self.backend == "pyautogui":
                import pyautogui
                pyautogui.write(text, interval=interval)
            else:
                from pynput.keyboard import Controller
                keyboard = Controller()
                for char in text:
                    keyboard.type(char)
                    time.sleep(interval)
            
            return {"success": True, "text": text}
        except Exception as e:
            logger.error(f"Keyboard type failed: {e}")
            return {"success": False, "error": str(e)}
    
    @_desktop_leased
    def press(self, key: str) -> Dict[str, Any]:
        """
        Press a key.
        
        Args:
            key: Key name (e.g., "enter", "tab", "escape", "shift")
            
        Returns:
            {"success": bool}
        """
        try:
            if self.backend == "pyautogui":
                import pyautogui
                pyautogui.press(key)
            else:
                from pynput.keyboard import Controller, Key
                keyboard = Controller()
                
                key_map = {
                    "enter": Key.enter,
                    "return": Key.enter,
                    "tab": Key.tab,
                    "escape": Key.esc,
                    "shift": Key.shift,
                    "ctrl": Key.ctrl,
                    "control": Key.ctrl,
                    "alt": Key.alt,
                    "space": Key.space,
                    "backspace": Key.backspace,
                    "delete": Key.delete,
                    "up": Key.up,
                    "down": Key.down,
                    "left": Key.left,
                    "right": Key.right,
                    "home": Key.home,
                    "end": Key.end,
                    "pageup": Key.page_up,
                    "pagedown": Key.page_down,
                }
                
                key_obj = key_map.get(key.lower(), key)
                keyboard.press(key_obj)
                keyboard.release(key_obj)
            
            return {"success": True, "key": key}
        except Exception as e:
            logger.error(f"Keyboard press failed: {e}")
            return {"success": False, "error": str(e)}
    
    @_desktop_leased
    def hotkey(self, *keys: str) -> Dict[str, Any]:
        """
        Press multiple keys simultaneously (e.g., Ctrl+C).
        
        Args:
            keys: Keys to press (e.g., "ctrl", "c")
            
        Returns:
            {"success": bool}
        """
        try:
            if self.backend == "pyautogui":
                import pyautogui
                pyautogui.hotkey(*keys)
            else:
                from pynput.keyboard import Controller, Key
                keyboard = Controller()
                
                key_map = {
                    "ctrl": Key.ctrl,
                    "control": Key.ctrl,
                    "shift": Key.shift,
                    "alt": Key.alt,
                    "cmd": Key.cmd,
                    "win": Key.cmd,
                }
                
                key_objs = []
                for key in keys:
                    key_objs.append(key_map.get(key.lower(), key))
                
                for key_obj in key_objs:
                    keyboard.press(key_obj)
                for key_obj in reversed(key_objs):
                    keyboard.release(key_obj)
            
            return {"success": True, "keys": keys}
        except Exception as e:
            logger.error(f"Keyboard hotkey failed: {e}")
            return {"success": False, "error": str(e)}


class VisionLoop:
    """
    Main vision loop coordinator for desktop automation.
    
    Implements: Capture → Analyze → Act → Verify cycle
    """
    
    def __init__(self, llm=None):
        """Initialize vision loop with optional LLM for image analysis."""
        self.capture = ScreenshotCapture()
        self.mouse = MouseControl()
        self.keyboard = KeyboardInput()
        self.llm = llm
        self.history = []
    
    def execute_sequence(
        self,
        instructions: str,
        max_iterations: int = 5,
        verify_callback: Callable[[Dict[str, Any]], bool] | None = None,
        action_callback: Callable[
            [str, Dict[str, Any], list[dict[str, Any]]], Dict[str, Any]
        ] | None = None,
        kill_switch: Any | None = None,
    ) -> Dict[str, Any]:
        """Run the bounded observe-act-verify loop under the desktop session lease."""
        try:
            with desktop_control_lease():
                return self._execute_sequence(
                    instructions,
                    max_iterations=max_iterations,
                    verify_callback=verify_callback,
                    action_callback=action_callback,
                    kill_switch=kill_switch,
                )
        except TimeoutError as exc:
            return {
                "success": False,
                "verified": False,
                "status": "needs_review",
                "error": str(exc),
                "steps": [],
            }

    def _execute_sequence(
        self,
        instructions: str,
        max_iterations: int = 5,
        verify_callback: Callable[[Dict[str, Any]], bool] | None = None,
        action_callback: Callable[
            [str, Dict[str, Any], list[dict[str, Any]]], Dict[str, Any]
        ] | None = None,
        kill_switch: Any | None = None,
    ) -> Dict[str, Any]:
        """
        Execute a sequence of UI automation steps.
        
        Args:
            instructions: Natural language description of what to do
            max_iterations: Maximum iterations for the vision loop
            verify_callback: Optional callback to verify completion
            
        Returns:
            {
                "success": bool,
                "steps": list,
                "final_screenshot": str (base64)
            }
        """
        if not isinstance(instructions, str) or not instructions.strip():
            raise ValueError("Desktop automation instructions must be non-empty text.")
        if not isinstance(max_iterations, int) or not 1 <= max_iterations <= 5:
            raise ValueError("Desktop automation must allow between 1 and 5 actions.")
        if action_callback is None:
            return {
                "success": False,
                "verified": False,
                "status": "needs_review",
                "error": "No action planner is configured; refusing to run a capture-only loop.",
                "steps": [],
            }

        steps: list[dict[str, Any]] = []
        executed_actions: list[dict[str, Any]] = []
        screenshot: Dict[str, Any] = {}

        for iteration in range(max_iterations + 1):
            if kill_switch is not None and getattr(kill_switch, "stopped", False):
                return {
                    "success": False,
                    "verified": False,
                    "status": "stopped",
                    "error": str(getattr(kill_switch, "reason", None) or "Stopped by kill switch."),
                    "steps": steps,
                }
            screenshot = self.capture.capture()
            if not screenshot.get("success"):
                return {
                    "success": False,
                    "verified": False,
                    "status": "needs_review",
                    "error": screenshot.get("error", "Screenshot capture failed."),
                    "steps": steps,
                }

            steps.append({
                "iteration": iteration + 1,
                "action": "capture",
                "dimensions": screenshot.get("dimensions"),
            })

            if verify_callback is not None:
                try:
                    verified = verify_callback(screenshot)
                except Exception as exc:
                    return {
                        "success": False,
                        "verified": False,
                        "status": "needs_review",
                        "error": f"Screen verification failed: {type(exc).__name__}: {exc}",
                        "steps": steps,
                    }
                if verified is True:
                    steps.append({
                        "iteration": iteration + 1,
                        "action": "verify",
                        "result": "completed",
                    })
                    return {
                        "success": True,
                        "verified": True,
                        "status": "completed",
                        "steps": steps,
                    }

            if iteration == max_iterations:
                break

            try:
                action = action_callback(instructions, screenshot, list(executed_actions))
            except Exception as exc:
                return {
                    "success": False,
                    "verified": False,
                    "status": "needs_review",
                    "error": f"Action planning failed: {type(exc).__name__}: {exc}",
                    "steps": steps,
                }
            if not isinstance(action, dict):
                return {
                    "success": False,
                    "verified": False,
                    "status": "needs_review",
                    "error": "Action planner returned an invalid response.",
                    "steps": steps,
                }
            if action.get("error"):
                return {
                    "success": False,
                    "verified": False,
                    "status": "needs_review",
                    "error": str(action["error"]),
                    "steps": steps,
                }

            action_type = action.get("action")
            if action_type == "click":
                x, y = action.get("x"), action.get("y")
                width, height = screenshot.get("dimensions", (0, 0))
                origin = screenshot.get("origin", (0, 0))
                if (
                    not isinstance(x, int) or isinstance(x, bool)
                    or not isinstance(y, int) or isinstance(y, bool)
                    or not isinstance(width, int) or not isinstance(height, int)
                    or not isinstance(origin, (tuple, list)) or len(origin) != 2
                    or not all(isinstance(value, int) and not isinstance(value, bool) for value in origin)
                    or not 0 <= x < width or not 0 <= y < height
                ):
                    return {
                        "success": False,
                        "verified": False,
                        "status": "needs_review",
                        "error": "Planned click is outside the captured screen bounds.",
                        "steps": steps,
                    }
                action_result = self.mouse.click(x + origin[0], y + origin[1])
            elif action_type == "type":
                text = action.get("text")
                if not isinstance(text, str) or not text or len(text) > 500:
                    return {
                        "success": False,
                        "verified": False,
                        "status": "needs_review",
                        "error": "Planned text must be non-empty and no longer than 500 characters.",
                        "steps": steps,
                    }
                action_result = self.keyboard.type_text(text)
            elif action_type == "press":
                key = action.get("key")
                if key not in {"tab", "escape", "left", "right", "up", "down"}:
                    return {
                        "success": False,
                        "verified": False,
                        "status": "needs_review",
                        "error": "Planned key is outside the safe navigation-key allowlist.",
                        "steps": steps,
                    }
                action_result = self.keyboard.press(key)
            else:
                return {
                    "success": False,
                    "verified": False,
                    "status": "needs_review",
                    "error": f"Unsupported desktop action: {action_type!r}.",
                    "steps": steps,
                }

            if not action_result.get("success"):
                return {
                    "success": False,
                    "verified": False,
                    "status": "needs_review",
                    "error": action_result.get("error", "Desktop action failed."),
                    "steps": steps,
                }

            executed_actions.append({"action": action_type, "status": "executed"})
            steps.append({
                "iteration": iteration + 1,
                "action": action_type,
                "status": "executed",
            })

        return {
            "success": False,
            "verified": False,
            "status": "needs_review",
            "error": "Action budget exhausted without independently verified completion.",
            "steps": steps,
        }
    
    def _analyze_screenshot(self, screenshot: Dict, instructions: str) -> Dict:
        """Analyze screenshot with LLM."""
        if not self.llm:
            return {"error": "LLM not available"}
        
        try:
            prompt = f"""
Analyze this screenshot and determine next steps for: {instructions}

Identify:
1. Current UI state
2. Relevant elements visible
3. Suggested next action

Be concise and actionable.
"""
            return {
                "error": (
                    "The configured local model is text-only; use OCR observations "
                    "to plan desktop actions."
                )
            }
        except Exception as e:
            logger.error(f"Screenshot analysis failed: {e}")
            return {"error": str(e)}


# Public API for tool registration
def check_target_safety(exe: Optional[str] = None, label: Optional[str] = None) -> Dict[str, Any]:
    """Guard desktop clicks/typing against HANDS_OFF apps and destructive button labels."""
    from core.safety import hands_off, is_risky_click, risky_kind

    blocked_app = hands_off(exe) if exe else None
    if blocked_app:
        return {
            "level": "block",
            "reason": f"Refusing to click or type inside {blocked_app} for safety.",
        }
    if label and is_risky_click(label):
        return {
            "level": "ask",
            "reason": f"Confirm before clicking '{label}' ({risky_kind(label)}).",
            "risky_kind": risky_kind(label),
        }
    return {"level": "safe", "reason": ""}


def annotate_screen_target(
    x: int,
    y: int,
    label: str = "",
    image_base64: Optional[str] = None,
) -> Dict[str, Any]:
    """Capture or decode a screenshot and draw a target crosshair + label for visual click verification."""
    try:
        import base64
        from io import BytesIO
        from PIL import Image, ImageDraw

        if image_base64:
            raw = base64.b64decode(image_base64)
            img = Image.open(BytesIO(raw)).convert("RGB")
        else:
            cap = ScreenshotCapture().capture()
            b64 = cap.get("image_base64") or cap.get("base64")
            if not cap.get("success") or not b64:
                return {"success": False, "error": cap.get("error", "Screenshot capture failed.")}
            raw = base64.b64decode(b64)
            img = Image.open(BytesIO(raw)).convert("RGB")

        tx = max(0, min(int(x), img.width - 1))
        ty = max(0, min(int(y), img.height - 1))
        draw = ImageDraw.Draw(img)
        r = 18
        draw.ellipse((tx - r, ty - r, tx + r, ty + r), outline="#A855F7", width=3)
        draw.line((tx - r - 8, ty, tx + r + 8, ty), fill="#F5A15D", width=2)
        draw.line((tx, ty - r - 8, tx, ty + r + 8), fill="#F5A15D", width=2)
        clean_label = " ".join(str(label or "").split())[:48]
        if clean_label:
            bx = min(tx + r + 6, max(0, img.width - 200))
            by = max(0, ty - 14)
            draw.rectangle((bx - 4, by - 2, bx + len(clean_label) * 7 + 6, by + 16), fill="#0D0D0F", outline="#A855F7")
            draw.text((bx, by), clean_label, fill="#E5E5E5")

        buf = BytesIO()
        img.save(buf, format="PNG")
        return {
            "success": True,
            "image_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
            "width": img.width,
            "height": img.height,
            "target": {"x": tx, "y": ty, "label": clean_label},
        }
    except Exception as exc:
        logger.error("Screen annotation failed: %s", exc)
        return {"success": False, "error": str(exc)}


def get_desktop_tools():
    """Return dictionary of desktop automation tools for registration."""
    capture = ScreenshotCapture()
    mouse = MouseControl()
    keyboard = KeyboardInput()
    
    return {
        "screenshot_capture": {
            "function": capture.capture,
            "description": "Capture screenshot from screen. Returns base64 image.",
        },
        "mouse_move": {
            "function": mouse.move,
            "description": "Move mouse to position (x, y).",
        },
        "mouse_click": {
            "function": mouse.click,
            "description": "Click mouse at position (x, y). Button: left/right/middle.",
        },
        "mouse_drag": {
            "function": mouse.drag,
            "description": "Drag mouse from (x1, y1) to (x2, y2).",
        },
        "keyboard_type": {
            "function": keyboard.type_text,
            "description": "Type text on keyboard.",
        },
        "keyboard_press": {
            "function": keyboard.press,
            "description": "Press a key (enter, tab, escape, etc.)",
        },
        "keyboard_hotkey": {
            "function": keyboard.hotkey,
            "description": "Press multiple keys simultaneously (e.g., Ctrl+C).",
        },
    }
