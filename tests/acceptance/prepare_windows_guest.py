"""Build a standalone Windows Sandbox fixture. Never launches or changes the host."""
from pathlib import Path
import subprocess
from tempfile import mkdtemp
from xml.sax.saxutils import escape
import shutil


def prepare():
    root = Path(__file__).resolve().parents[2]
    out = root / "results/reliability"
    out.mkdir(parents=True, exist_ok=True)
    folder = Path(mkdtemp(prefix="windows-guest-", dir=out))
    payload = folder / "fixture"
    payload.mkdir()
    subprocess.run(["uv", "python", "install", "--no-bin", "--no-registry", "--install-dir",
                    str(payload / "python"), "3.13"], check=True)
    python = next((payload / "python").glob("cpython-*/python.exe")).resolve()
    if not python.is_relative_to(payload):
        raise ValueError("Guest Python must be contained in the staged fixture")
    subprocess.run(["uv", "pip", "install", "--python", str(python), "--target", str(payload),
                    "pyautogui", "pygetwindow", "mss", "pillow"], check=True)
    for name in ("tools/desktop_tools.py", "tools/advanced_desktop_tools.py",
                 "tests/acceptance/desktop_guest.py"):
        shutil.copyfile(root / name, payload / Path(name).name)
    subprocess.run([str(python), "-B", "-c",
                    "import tkinter, mss, PIL, pyautogui, pygetwindow; from advanced_desktop_tools import WindowManager; from desktop_tools import ScreenshotCapture, KeyboardInput, MouseControl; assert WindowManager().backend == 'pygetwindow'; print(tkinter.Tcl().eval('info patchlevel'))"],
                   cwd=payload, check=True)
    command = str(Path("C:/Fixture") / python.relative_to(payload))
    config = folder / "Arani.wsb"
    config.write_text(f"""<Configuration>
  <Networking>Disable</Networking>
  <ClipboardRedirection>Disable</ClipboardRedirection>
  <PrinterRedirection>Disable</PrinterRedirection>
  <AudioInput>Disable</AudioInput>
  <VideoInput>Disable</VideoInput>
  <MappedFolders><MappedFolder>
    <HostFolder>{escape(str(payload))}</HostFolder>
    <SandboxFolder>C:\\Fixture</SandboxFolder>
    <ReadOnly>true</ReadOnly>
  </MappedFolder></MappedFolders>
  <LogonCommand><Command>cmd.exe /k {command} -B C:\\Fixture\\desktop_guest.py</Command></LogonCommand>
</Configuration>""", encoding="utf-8")
    print(config)


if __name__ == "__main__":
    prepare()
