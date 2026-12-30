"""Local-only Windows commands issued by the native client. No model execution."""
import ctypes
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
HELP = """Native commands
/models   /model chat|task|embedding model-id   /brief   /apps [search]   /topics   /watch topic   /unwatch topic
/routines   /startup message   /idle minutes message   /forget number
/pause job-id   /resume job-id   /cancel job-id
/steer instruction (next agent turn)
/preview   /organize   /move old.txt | new.txt   /copy old.txt | new.txt
/trash file.txt   /history   /undo   /rollback workspace-relative-file
/volume 0-100   /brightness 0-100   /theme dark or light   /wallpaper desktop-image.jpg   /wifi on or off
Desktop paths are relative to your Desktop. Trash moves to Arani Trash.
Watches send the supplied topic to news search every 30 minutes.
Startup and idle reminders run while Arani Desktop is open."""


def connect(root):
    (root / "data").mkdir(exist_ok=True)
    db = sqlite3.connect(root / "data/native-controls.db", timeout=5)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, action TEXT, data TEXT);
    CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT, text TEXT, seconds INTEGER, due REAL DEFAULT 0, seen TEXT DEFAULT '[]',
        UNIQUE(kind,text));
    """)
    return db


def location(desktop, name):
    p = Path(name.strip())
    if not p.parts or p.anchor or ":" in name or ".." in p.parts:
        raise ValueError("Use a relative Desktop path.")
    target = desktop / p
    if target.is_symlink() or not target.resolve().is_relative_to(desktop.resolve()):
        raise ValueError("Desktop links outside the folder are unsupported.")
    return target


def fingerprint(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def plan(desktop):
    for file in sorted(desktop.iterdir()):
        if not file.is_file() or file.is_symlink() or file.name.startswith((".", "~")):
            continue
        for folder, extensions in [("Images", ".png .jpg .jpeg .webp .gif"),
                                   ("Documents", ".pdf .docx .txt .md .xlsx .csv .pptx"),
                                   ("Media", ".wav .mp3 .mp4 .mov"), ("Archives", ".zip .7z")]:
            if file.suffix.lower() in extensions.split():
                yield file.name, str(Path(folder) / file.name)


def wifi_status() -> dict[str, object]:
    """Read Wi-Fi adapter state across Windows (`netsh`), macOS (`networksetup`), and Linux (`nmcli`)."""
    import re
    import shutil
    import subprocess

    if sys.platform == "darwin" and shutil.which("networksetup"):
        try:
            proc = subprocess.run(["networksetup", "-getairportpower", "en0"], capture_output=True, text=True, timeout=5, check=False)
            out = (proc.stdout or "").lower()
            state = "on" if "on" in out else ("off" if "off" in out else "unknown")
            return {"available": proc.returncode == 0, "state": state, "interface": "en0", "ssid": "", "signal": ""}
        except Exception as exc:
            return {"available": False, "state": "unknown", "interface": "en0", "ssid": "", "signal": "", "error": str(exc)[:200]}

    if sys.platform.startswith("linux") and shutil.which("nmcli"):
        try:
            proc = subprocess.run(["nmcli", "radio", "wifi"], capture_output=True, text=True, timeout=5, check=False)
            out = (proc.stdout or "").strip().lower()
            state = "on" if out == "enabled" else ("off" if out == "disabled" else "unknown")
            return {"available": proc.returncode == 0, "state": state, "interface": "wifi", "ssid": "", "signal": ""}
        except Exception as exc:
            return {"available": False, "state": "unknown", "interface": "wifi", "ssid": "", "signal": "", "error": str(exc)[:200]}

    if sys.platform != "win32":
        return {"available": False, "state": "unknown", "interface": "", "ssid": "", "signal": ""}
    try:
        proc = subprocess.run(
            ["netsh", "wlan", "show", "interfaces"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        out = proc.stdout or ""
        if "no wireless interface" in out.lower() or (proc.returncode != 0 and not out.strip()):
            return {"available": False, "state": "unknown", "interface": "", "ssid": "", "signal": ""}
        name = (re.search(r"^\s*Name\s*:\s*(.+)$", out, re.MULTILINE) or [None, "Wi-Fi"])[1].strip()
        raw_state = (re.search(r"^\s*State\s*:\s*(.+)$", out, re.MULTILINE) or [None, ""])[1].strip().lower()
        ssid = (re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.MULTILINE) or [None, ""])[1].strip()
        signal = (re.search(r"^\s*Signal\s*:\s*(.+)$", out, re.MULTILINE) or [None, ""])[1].strip()
        # Check adapter administrative state so disabled adapters report 'off'.
        adm = subprocess.run(
            ["netsh", "interface", "show", "interface", f"name={name}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        adm_out = (adm.stdout or "").lower()
        enabled = "disabled" not in adm_out
        if not enabled:
            state = "off"
        elif "connected" in raw_state and "disconnected" not in raw_state:
            state = "on"
        else:
            state = "on" if enabled else "off"
        return {"available": True, "state": state, "raw_state": raw_state or ("enabled" if enabled else "disabled"), "interface": name, "ssid": ssid, "signal": signal}
    except Exception as exc:
        return {"available": False, "state": "unknown", "interface": "", "ssid": "", "signal": "", "error": str(exc)[:200]}


def setting(kind, value=None):
    if kind == "wifi":
        import shutil
        import subprocess

        info = wifi_status()
        if not info.get("available"):
            raise ValueError(str(info.get("error") or "Wi-Fi adapter unavailable."))
        iface = str(info.get("interface") or "Wi-Fi")
        if value is not None:
            norm = str(value).strip().lower()
            if norm not in ("on", "off"):
                raise ValueError("Use on or off.")
            if sys.platform == "darwin" and shutil.which("networksetup"):
                cmd = ["networksetup", "-setairportpower", iface, norm]
            elif sys.platform.startswith("linux") and shutil.which("nmcli"):
                cmd = ["nmcli", "radio", "wifi", norm]
            else:
                admin = "enabled" if norm == "on" else "disabled"
                cmd = ["netsh", "interface", "set", "interface", f"name={iface}", f"admin={admin}"]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=8, check=False)
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "OS refused Wi-Fi change.").strip()
                raise OSError(detail[:240])
            time.sleep(0.3)
            return str(wifi_status().get("state") or norm)
        return str(info.get("state") or "unknown")
    if kind == "volume":
        if sys.platform == "darwin":
            import subprocess
            if value is not None:
                v = int(value)
                if not 0 <= v <= 100:
                    raise ValueError("Volume must be 0 to 100.")
                subprocess.run(["osascript", "-e", f"set volume output volume {v}"], capture_output=True, timeout=5, check=True)
            out = subprocess.run(["osascript", "-e", "output volume of (get volume settings)"], capture_output=True, text=True, timeout=5, check=True)
            return (out.stdout or "").strip()
        if sys.platform.startswith("linux"):
            import re
            import shutil
            import subprocess
            if shutil.which("pactl"):
                if value is not None:
                    v = int(value)
                    if not 0 <= v <= 100:
                        raise ValueError("Volume must be 0 to 100.")
                    subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{v}%"], capture_output=True, timeout=5, check=True)
                out = subprocess.run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], capture_output=True, text=True, timeout=5, check=True)
                m = re.search(r"(\d+)%", out.stdout or "")
                return m.group(1) if m else "unknown"
            raise ValueError("Linux volume control requires pactl.")
        from tools.windows_audio import volume
        return volume(value)
    if kind == "theme":
        if sys.platform == "darwin":
            import subprocess
            if value is not None:
                if value not in ("dark", "light"):
                    raise ValueError("Use dark or light.")
                flag = "true" if value == "dark" else "false"
                subprocess.run(["osascript", "-e", f'tell app "System Events" to tell appearance preferences to set dark mode to {flag}'], capture_output=True, timeout=5, check=True)
            out = subprocess.run(["osascript", "-e", 'tell app "System Events" to tell appearance preferences to get dark mode'], capture_output=True, text=True, timeout=5, check=True)
            return "dark" if (out.stdout or "").strip().lower() == "true" else "light"
        if sys.platform.startswith("linux"):
            import shutil
            import subprocess
            if not shutil.which("gsettings"):
                raise ValueError("Linux theme control requires gsettings.")
            if value is not None:
                if value not in ("dark", "light"):
                    raise ValueError("Use dark or light.")
                scheme = "prefer-dark" if value == "dark" else "prefer-light"
                subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", scheme], capture_output=True, timeout=5, check=True)
            out = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"], capture_output=True, text=True, timeout=5, check=True)
            return "dark" if "dark" in (out.stdout or "").lower() else "light"
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                            0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            if value is not None:
                if value not in ("dark", "light"):
                    raise ValueError("Use dark or light.")
                winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, int(value == "light"))
            return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
    if kind == "wallpaper":
        buf = ctypes.create_unicode_buffer(32768)
        spi = ctypes.windll.user32.SystemParametersInfoW
        if value is not None and not spi(20, 0, ctypes.c_wchar_p(value), 3):
            raise OSError("Windows refused this wallpaper.")
        if not spi(115, len(buf), buf, 0):
            raise OSError("Cannot read wallpaper.")
        return buf.value
    if kind == "brightness":
        from win32com.client import GetObject
        wmi = GetObject(r"winmgmts:\\.\root\wmi")
        panels = list(wmi.ExecQuery("SELECT * FROM WmiMonitorBrightness WHERE Active=True"))
        if len(panels) != 1:
            raise ValueError("Requires one supported internal display.")
        if value is not None:
            if not 0 <= int(value) <= 100:
                raise ValueError("Brightness must be 0 to 100.")
            methods = list(wmi.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods WHERE Active=True"))
            if len(methods) != 1:
                raise ValueError("Display controls unavailable.")
            methods[0].WmiSetBrightness(0, int(value))
            time.sleep(.2)
            return setting(kind)
        return str(panels[0].CurrentBrightness)
    raise ValueError("Unsupported setting.")


def change(db, desktop, kind, arg):
    import shutil
    db.execute("BEGIN IMMEDIATE")
    if kind == "undo":
        row = db.execute("SELECT * FROM history ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return "No local changes to undo."
        number, action, data = row
        info = json.loads(data)
        if action in ("copy", "move", "trash", "organize"):
            source, target = (location(desktop, info[k]) for k in ("from", "to"))
            if not target.is_file() or fingerprint(target) != info["digest"]:
                raise ValueError("Destination changed. Undo stopped.")
            if action == "copy":
                target.unlink()
            else:
                if source.exists():
                    raise ValueError("Original path is occupied.")
                target.rename(source)
        else:
            if setting(action) != info["after"]:
                raise ValueError("Setting changed since the action.")
            if setting(action, info["before"]) != info["before"]:
                raise ValueError("Could not verify restoration.")
        db.execute("DELETE FROM history WHERE id=?", (number,))
        db.commit()
        return f"Undid {action}."
    if kind in ("volume", "brightness", "theme", "wallpaper", "wifi"):
        before = setting(kind)
        if kind == "wallpaper":
            target = location(desktop, arg)
            if not target.is_file() or target.suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp"}:
                raise ValueError("Choose a Desktop image.")
            arg = str(target)
        after = setting(kind, arg)
        if before == after:
            return "No setting change detected."
        db.execute("INSERT INTO history(action,data) VALUES(?,?)",
                   (kind, json.dumps({"before": before, "after": after})))
        db.commit()
        return f"{kind} now {after}."
    if kind == "organize":
        pairs = list(plan(desktop))
    elif kind == "trash":
        pairs = [(arg, str(Path("Arani Trash") / Path(arg).name))]
    else:
        pairs = [arg.split("|", 1)]
    count = 0
    for old, new in pairs:
        source, target = location(desktop, old), location(desktop, new)
        if not source.is_file() or target.exists():
            raise ValueError(f"Missing source or occupied destination. {count} completed.")
        digest = fingerprint(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        if kind == "copy":
            with source.open("rb") as src, target.open("xb") as dest:
                shutil.copyfileobj(src, dest)
        else:
            source.rename(target)
        db.execute("INSERT INTO history(action,data) VALUES(?,?)",
                   (kind, json.dumps({"from": old, "to": new, "digest": digest})))
        db.commit()
        count += 1
    return f"{count} files processed. /undo reverses one file at a time."


def poll(db, startup, idle, search=None):
    notices = []
    now = time.time()
    for number, kind, text, seconds, due, seen in db.execute("SELECT * FROM rules").fetchall():
        if kind == "startup":
            if startup:
                notices.append(text)
        elif kind == "idle":
            entered = idle >= seconds
            if entered != bool(due):
                db.execute("UPDATE rules SET due=? WHERE id=?", (int(entered), number))
                db.commit()
                if entered:
                    notices.append(text)
        elif kind == "watch" and due <= now:
            if not db.execute("UPDATE rules SET due=? WHERE id=? AND due<=?",
                              (now + 1800, number, now)).rowcount:
                db.commit()
                continue
            db.commit()
            if search is None:
                from tools.web_intelligence import WebIntelligence
                search = WebIntelligence().search_news
            results = search(text)
            if not results.get("success"):
                notices.append(f"News unavailable for {text}. Will retry.")
                continue
            known = json.loads(seen)
            for item in results["results"]:
                url = item["url"].split("#", 1)[0]
                if url not in known:
                    known.append(url)
                    notices.append(f"NEWS • {text} • {item['title']}\n{url}")
            db.execute("UPDATE rules SET seen=? WHERE id=?", (json.dumps(known[-200:]), number))
            db.commit()
    return "\n".join(notices)


def routine(root, op, arg):
    from core.scheduler.store import SchedulerStore
    store = SchedulerStore(root / "data/arani_scheduler.db")
    if op == "routines":
        return "\n".join(f"{j.job_id}  {j.status}  {j.name}  {j.next_run or ''}" for j in store.list_jobs())
    with store._connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT data FROM scheduled_jobs WHERE job_id=?", (arg,)).fetchone()
        if not row:
            raise ValueError("Unknown job ID.")
        job = json.loads(row[0])
        if job["status"] not in {"pending", "paused"}:
            raise ValueError("Only pending or paused jobs can change here.")
        job["status"] = {"pause": "paused", "resume": "pending", "cancel": "cancelled"}[op]
        if op == "cancel":
            job["enabled"] = False
        conn.execute("UPDATE scheduled_jobs SET data=? WHERE job_id=?", (json.dumps(job), arg))
        return job["status"]


def configure_model(root, arg):
    import re
    import tempfile
    import yaml
    path = root / "config.yaml"
    raw = path.read_bytes()
    config = yaml.safe_load(raw)
    model = config["model"]
    roles = ("chat", "task", "embedding")
    if not arg:
        return "\n".join(f"{role}: {model.get(role + '_model', 'default')}" for role in roles)
    role, _, name = arg.partition(" ")
    if role == "provider":
        if name not in {"auto", "groq", "huggingface", "openrouter", "openai", "gemini"}:
            raise ValueError("Unsupported provider")
        pattern = r'(?m)^    provider:[ \t]*[^#\r\n]*'
        updated, n = re.subn(pattern, f"    provider: {json.dumps(name)} ", raw.decode("utf8"))
        model["cloud"]["provider"] = name
    else:
        if role not in roles or not re.fullmatch(r"[\w.:/-]{1,180}", name):
            raise ValueError("Use /model chat|task|embedding model-id")
        key = role + "_model"
        text = raw.decode("utf8")
        pattern = rf'(?m)^  {key}:[ \t]*[^#\r\n]*'
        updated, n = re.subn(pattern, f"  {key}: {json.dumps(name)}", text)
        model[key] = name
    if n != 1 or yaml.safe_load(updated) != config:
        raise ValueError("Configuration layout not supported. No changes made.")
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as f:
        tmp = Path(f.name)
        f.write(updated.encode())
    try:
        if path.read_bytes() != raw:
            raise ValueError("Configuration changed. Try again.")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return f"{role} model saved. Restart the gateway to apply."


def read_attachment(name):
    from tools.data_analysis import WorkspaceDataTools
    from tools.filesystem import AraniFilesystem
    path = Path(name)
    if not path.is_absolute() or not path.is_file() or path.stat().st_size > 10_000_000:
        raise ValueError("Choose a local document up to 10 MB.")
    reader = WorkspaceDataTools(AraniFilesystem(str(path.parent)))
    extract = {".docx": reader.extract_docx_text, ".pdf": reader.extract_pdf_text,
               ".pptx": reader.extract_pptx_text}[path.suffix.lower()]
    text = extract(path.name)["text"]
    if not text.strip():
        raise ValueError("No text found in this document.")
    return text[:20000] + (" [preview truncated]" if len(text) > 20000 else "")


def run(command, root=ROOT, desktop=None):
    op, _, arg = command.strip().removeprefix("/").partition(" ")
    arg = arg.strip()
    if op == "providers":
        import yaml
        cloud = yaml.safe_load((root / "config.yaml").read_bytes())["model"].get("cloud") or {}
        return (f"Preferred cloud provider: {cloud.get('provider', 'auto')}\n"
                f"Cloud enabled in configuration: {bool(cloud.get('enabled'))}\n\n"
                + configure_model(root, "") + "\n\nChanging preference does not enable cloud access or set credentials.")
    if op in {"models", "model"}:
        return configure_model(root, arg if op == "model" else "")
    if op == "document":
        return read_attachment(arg)
    if op == "help":
        return HELP
    if op == "brief":
        from core.heartbeat import ProactiveHeartbeat
        return ProactiveHeartbeat(root).build_daily_brief()
    if op == "apps":
        from tools.windows_catalog import catalog, matches
        apps = catalog()
        return "\n".join([m[1] for m in matches(arg, apps)] if arg else sorted(apps)) or "No matches."
    if op == "startup" and not arg and not (root / "data/native-controls.db").exists():
        return ""
    with connect(root) as db:
        if op in {"startup", "tick"} and not arg:
            import win32api
            idle = ((win32api.GetTickCount() - win32api.GetLastInputInfo()) & 0xffffffff) / 1000
            return poll(db, op == "startup", idle)
        if op in {"startup", "idle", "watch"}:
            seconds = 0
            if op == "idle":
                minutes, _, arg = arg.partition(" ")
                seconds = int(minutes) * 60
                if not 60 <= seconds <= 86400:
                    raise ValueError("Idle duration must be 1 to 1440 minutes.")
            if not 1 <= len(arg) <= 500:
                raise ValueError("Supply a message or topic of 1 to 500 characters.")
            db.execute("INSERT OR IGNORE INTO rules(kind,text,seconds) VALUES(?,?,?)", (op, arg, seconds))
            return "Saved. View with /routines."
        if op == "forget":
            return f"Removed {db.execute('DELETE FROM rules WHERE id=?', (int(arg),)).rowcount} rules."
        if op == "unwatch":
            return f"Removed {db.execute('DELETE FROM rules WHERE kind=? AND text=?', ('watch', arg)).rowcount} topics."
        if op in {"pause", "resume", "cancel"}:
            return routine(root, op, arg)
        if op == "routine-panel":
            from core.scheduler.store import SchedulerStore
            items = [{"local": i, "name": text, "kind": kind, "minutes": seconds // 60}
                     for i, kind, text, seconds in db.execute("SELECT id,kind,text,seconds FROM rules ORDER BY id DESC")]
            jobs = SchedulerStore(root / "data/arani_scheduler.db").list_jobs()
            items.extend({"id": j.job_id, "name": j.name, "status": j.status, "kind": j.schedule_type,
                          "next": j.next_run or j.run_at or ""} for j in jobs if j.status not in {"completed", "cancelled"})
            return json.dumps(items)
        if op in {"topics", "routines"}:
            lines = [f"{i}  {kind}  {text}" for i, kind, text in db.execute("SELECT id,kind,text FROM rules")
                     if op == "routines" or kind == "watch"]
            if op == "routines":
                lines.append(routine(root, op, arg))
            return "\n".join(lines).strip() or "Nothing scheduled."
        if op in {"history", "rollback"}:
            from core.checkpoints import CheckpointManager
            workspace = (root / "workspace/projects").resolve()
            checkpoints = CheckpointManager(workspace / ".arani_checkpoints")
            if op == "rollback":
                file = location(workspace, arg)
                restored = checkpoints.rollback(target_file=file.relative_to(workspace))
                return f"Reversed one change to {arg}." if restored else "No checkpoint for this path."
            entries = [f"Desktop {i} {kind} {data}" for i, kind, data in
                       db.execute("SELECT * FROM history ORDER BY id DESC LIMIT 15")]
            for item in reversed(checkpoints.list_checkpoints(limit=15)):
                file = Path(item["path"])
                if file.is_relative_to(workspace):
                    entries.append(f"Workspace {item['reason']}  {file.relative_to(workspace)}")
            return "\n".join(entries) or "No changes."
        if op not in {"preview", "organize", "undo", "move", "copy", "trash", "volume", "brightness", "theme", "wallpaper", "wifi"}:
            return HELP
        if desktop is None:
            from win32com.shell import shell, shellcon
            desktop = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, None, 0))
        if op == "preview":
            return "\n".join(f"{src} → {dst}" for src, dst in plan(desktop)) or "Nothing to organize."
        return change(db, desktop, op, arg)


if __name__ == "__main__":
    try:
        result = run(sys.argv[1])
        if result:
            print(result)
    except Exception as exc:
        print(f"Local command failed: {exc}")
