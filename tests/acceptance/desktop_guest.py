"""Only run in a disposable, disconnected sandbox."""
from pathlib import Path
import os
import socket
import subprocess
import tempfile

if os.name == "nt":
    import getpass
    if (getpass.getuser().lower() != "wdagutilityaccount" or
            Path(__file__).resolve().parent != Path("C:/Fixture")):
        raise SystemExit("Requires Windows Sandbox and the dedicated fixture mapping")
    import ctypes
    ctypes.windll.user32.SetProcessDPIAware()
    # Verify that a child also has no non-loopback network interface.
    subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                    "$ErrorActionPreference='Stop'; if (Get-NetAdapter | Where-Object Status -eq Up) {exit 1}"],
                   check=True)
    print("Windows Sandbox guest and disconnected child verified")
elif not Path("/.dockerenv").exists() or os.getuid() == 0 or [n for _, n in socket.if_nameindex()] != ["lo"]:
    raise SystemExit("Requires a non-root, disconnected Docker guest")

scratch = Path(tempfile.mkdtemp())

import tkinter as tk
from PIL import Image
from desktop_tools import ScreenshotCapture, KeyboardInput, MouseControl
from advanced_desktop_tools import WindowManager

root = tk.Tk()
if os.name == "nt":
    dpi = ctypes.windll.user32.GetDpiForWindow(root.winfo_id())
    if not dpi:
        raise RuntimeError("Cannot measure guest DPI")
    print(f"Windows guest DPI {dpi}, scale {dpi / 96:.0%}")
root.title("Arani input fixture")
root.geometry("800x600+0+0")
root.attributes("-topmost", True)
clicks = []
field = tk.Entry(root)
field.place(x=100, y=120, width=400)
button = tk.Button(root, text="Start", command=lambda: (clicks.append(True), field.focus_force()))
button.place(x=450, y=275, width=100, height=50)
root.update()
result = ScreenshotCapture().capture(str(scratch / "screen.png"))
assert result["success"], result
with Image.open(scratch / "screen.png") as image:
    assert image.size == (root.winfo_screenwidth(), root.winfo_screenheight()) and len(image.getcolors(1000000)) > 2
print("desktop_001 screenshot verified")
manager = WindowManager()
titles = lambda: [w["title"] for w in manager.get_all_windows()["windows"]]
assert root.title() in titles()
print("desktop_002 title verified")
mouse = MouseControl()
keyboard = KeyboardInput()
mouse.click(button.winfo_rootx() + 50, button.winfo_rooty() + 25)
root.update()
assert clicks == [True] and root.focus_get() == field
print("desktop_003 click and focus verified")
# Move and resize the target before typing. Re-observe geometry after each change.
for scale in (1.25, 1.5):
    button.place_configure(x=80, y=200, width=int(100 * scale), height=int(50 * scale))
    root.update()
    mouse.click(button.winfo_rootx() + button.winfo_width() // 2,
                button.winfo_rooty() + button.winfo_height() // 2)
    root.update()
    assert clicks.pop() and clicks == [True] and root.focus_get() == field
print("Resized controls verified; OS display scaling requires separate guest runs")
keyboard.type_text("Hello, Arani")
root.update()
assert field.get() == "Hello, Arani", repr(field.get())
print("desktop_004 exact text verified")

def launch():
    editor = tk.Toplevel(root)
    editor.title("Guest text editor")
    entry = tk.Entry(editor)
    entry.pack()
    entry.focus_force()
    editor.bind("<Control-s>", lambda e: (scratch / "test.txt").write_text(entry.get()))
    editor.bind("<Control-w>", lambda e: editor.destroy())

button.config(command=launch)
mouse.click(button.winfo_rootx() + 50, button.winfo_rooty() + 25)
root.update()
assert "Guest text editor" in titles()
root.update()
keyboard.type_text("Test")
root.update()
keyboard.hotkey("ctrl", "s")
root.update()
keyboard.hotkey("ctrl", "w")
root.update()
assert (scratch / "test.txt").read_text() == "Test"
assert "Guest text editor" not in titles() and root.title() in titles()
print("desktop_005 saved text and editor closure verified")
root.destroy()
