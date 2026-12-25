"""Pure safety, path, URL, MCP, click, and redaction policy for Arani.

Clean-room Python implementation covering secret/system/read-only path checks,
Windows HANDS_OFF apps, destructive click detection, SSRF validation, MCP tool
classification, and secret redaction for logs and diagnostics.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from pathlib import PurePosixPath
from typing import Any, Iterable
from urllib.parse import urlparse

SAFE = "safe"
ASK = "ask"
BLOCK = "block"

READ_ONLY_REASON = "That is raw evidence in your second brain, so it is read-only."


def _slash(path: str | os.PathLike[str] | None) -> str:
    return str(path or "").replace("\\", "/")


def _is_abs(p: str) -> bool:
    return p.startswith("/") or bool(re.match(r"^[a-zA-Z]:/", p))


def _norm(p: str | os.PathLike[str], home: str | os.PathLike[str]) -> str:
    s = _slash(p).strip()
    h = _slash(home).rstrip("/")
    if s == "~":
        raw = h
    elif s.startswith("~/"):
        raw = f"{h}/{s[2:]}"
    elif _is_abs(s):
        raw = s
    else:
        raw = f"{h}/{s}"
    # Keep Windows drive prefix intact while collapsing '..' and '.'
    drive = ""
    if re.match(r"^[a-zA-Z]:/", raw):
        drive = raw[:2]
        raw = raw[2:]
    normalized = os.path.normpath(raw).replace("\\", "/")
    if not normalized.startswith("/"):
        normalized = f"/{normalized}"
    result = f"{drive}{normalized}"
    return result[:-1] if len(result) > 3 and result.endswith("/") else result


def _rel(abs_path: str, home: str) -> str:
    h = _slash(home).rstrip("/")
    if abs_path.lower() == h.lower():
        return ""
    if abs_path.lower().startswith(h.lower() + "/"):
        return abs_path[len(h) + 1 :]
    return abs_path


def _both_of(abs_path: str) -> list[str]:
    """Return both the normalized path and its realpath (resolving symlinks)."""
    try:
        real = _slash(os.path.realpath(abs_path))
    except OSError:
        return [abs_path]
    if os.name == "nt":
        if real.lower() == abs_path.lower():
            return [abs_path]
    elif real == abs_path:
        return [abs_path]
    return [abs_path, real]


_SECRET_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"(^|/)\.ssh(/|$)",
        r"(^|/)\.gnupg(/|$)",
        r"(^|/)\.aws(/|$)",
        r"(^|/)\.azure(/|$)",
        r"(^|/)\.kube/config$",
        r"(^|/)\.docker/config\.json$",
        r"(^|/)\.netrc$",
        r"(^|/)\.npmrc$",
        r"(^|/)\.pypirc$",
        r"(^|/)\.git-credentials$",
        r"(^|/)\.config/(gh|gcloud)(/|$)",
        r"(^|/)\.gg/auth\.json$",
        r"(^|/)\.env(\.[\w-]+)?$",
        r"\.(pem|p12|pfx|key|keystore|jks)$",
        r"(^|/)id_(rsa|ed25519|ecdsa|dsa)(\.pub)?$",
        r"(^|/)\.(bash|zsh|fish)_history$",
        r"(^|/)AppData/(Roaming/Microsoft/(Credentials|Protect|Crypto)|Local/Microsoft/Credentials)(/|$)",
        r"/(User Data|Profiles)/.*/(Cookies|Login Data|logins\.json|key4\.db|Web Data)(-journal)?$",
        r"(^|/)\.local/share/(keyrings|kwalletd)(/|$)",
        r"(^|/)\.password-store(/|$)",
        r"(^|/)\.mozilla/.*/(cookies\.sqlite|logins\.json|key4\.db|cert9\.db)$",
    )
)

_PRIVATE_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"(^|/)AppData/Local/Packages(/|$)",
        r"(^|/)Library/(Containers|Group Containers|Mail|Messages|Safari|Calendars|Photos|Accounts)(/|$)",
    )
)

_NO_WRITE_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"(^|/)\.(zshrc|zprofile|zshenv|zlogin|bashrc|bash_profile|profile|login|inputrc)$",
        r"(^|/)\.config/fish(/|$)",
        r"(^|/)\.gitconfig$",
        r"(^|/)\.ssh(/|$)",
        r"(^|/)Start Menu/Programs/Startup(/|$)",
        r"(^|/)Documents/(Windows)?PowerShell/.*profile\.ps1$",
        r"^[a-z]:/(Windows|Program Files( \(x86\))?|ProgramData)(/|$)",
        r"(^|/)\.config/(autostart|systemd|environment\.d)(/|$)",
        r"\.desktop$",
    )
)

_RISKY_CLICK_RE = re.compile(
    r"(?:^|[^a-zA-Z])("
    r"delete|remove|erase|destroy|wipe|reset|deactivate|"
    r"close (?:my |your )?account|"
    r"cancel (?:my |your |the )?(?:subscription|plan|membership|account|order)|"
    r"unsubscribe|pay|purchase|buy|place (?:the |your )?order|checkout|check out|"
    r"confirm (?:payment|order|purchase|transfer)|"
    r"send|transfer|withdraw|uninstall|empty trash|discard|"
    r"sign out|log out|logout|format|revoke|publish|"
    r"envía|enviar|borra|borrar|elimina|eliminar|compra|comprar|paga|pagar|publica|publicar|transfiere|transferir|"
    r"envoie|envoyer|supprime|supprimer|efface|effacer|achète|acheter|paie|payer|publie|publier|virement|"
    r"sende|senden|lösche|löschen|kaufe|kaufen|bezahle|bezahlen|veröffentliche|überweise|"
    r"envie|apague|apagar|exclua|excluir|compre|pague|publique|transfira|"
    r"отправь|отправить|удали|удалить|купи|купить|оплати|оплатить|опубликуй|переведи"
    r")(?![a-zA-Z])|"
    r"أرسل|ارسل|احذف|امسح|اشتر|ادفع|انشر|"
    r"भेजो|भेजें|हटाओ|हटाएं|डिलीट|खरीदो|खरीदें|भुगतान|"
    r"发送|删除|购买|付款|支付|发布|转账|"
    r"送信|送って|削除|購入|支払|投稿|送金|"
    r"보내|전송|삭제|구매|결제|게시|송금",
    re.IGNORECASE,
)

WINDOWS_DENY_TEXT_RE = re.compile(
    r"""(?:^|[;&|({'\r\n"]|\b(?:cmd|powershell|pwsh)(?:\.exe)?\s+(?:[/-]\w+\s+)*)\s*
        @?(?:(?:[a-z]:)?[\\/\w.-]*[\\/])?
        (?:
            (?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher\s+/w|
               remove-item|ri|rm|clear-disk|initialize-disk|format-volume|remove-partition|
               remove-volume|stop-computer|restart-computer|stop-process|invoke-expression|iex)
               (?:\.exe)?(?=[\s/;"']|$)
          | format(?:\.com|\.exe)?\s+(?:[a-z]:|/)
          | sc(?:\.exe)?\s+delete\b
          | reg(?:\.exe)?\s+(?:delete|import|restore)\b
          | vssadmin(?:\.exe)?\s+delete\b
          | (?:powershell|pwsh)(?:\.exe)?\s+(?:-\w+\s+)*-e(?:nc(?:odedcommand)?)?\s
        )""",
    re.IGNORECASE | re.VERBOSE,
)

WINDOWS_SAFE_COMBOS = [
    frozenset({"control", k}) for k in ("l", "t", "f", "c", "a", "z", "r", "tab", "=", "+", "-")
] + [
    frozenset({"shift", "tab"}),
    frozenset({"option", "tab"}),
    frozenset({"control", "shift", "tab"}),
    frozenset({"control", "shift", "t"}),
]
WINDOWS_CONFIRM_COMBOS = [frozenset({"shift", "forwarddelete"})]
WINDOWS_GLOBAL_COMBOS = [
    frozenset({"cmd"}),
    frozenset({"cmd", "s"}),
    frozenset({"cmd", "r"}),
    frozenset({"cmd", "tab"}),
    frozenset({"control", "escape"}),
    frozenset({"option", "tab"}),
    frozenset({"option", "shift", "tab"}),
]

_HANDS_OFF_EXES: dict[str, str] = {
    "cmd": "Command Prompt",
    "powershell": "PowerShell",
    "powershell_ise": "PowerShell ISE",
    "pwsh": "PowerShell",
    "windowsterminal": "Windows Terminal",
    "openconsole": "Console",
    "conhost": "Console",
    "mintty": "mintty",
    "wsl": "WSL",
    "wslhost": "WSL",
    "wslg": "WSL",
    "alacritty": "Alacritty",
    "wezterm-gui": "WezTerm",
    "wezterm": "WezTerm",
    "hyper": "Hyper",
    "tabby": "Tabby",
    "warp": "Warp",
    "putty": "PuTTY",
    "regedit": "Registry Editor",
    "mmc": "Management Console",
    "taskmgr": "Task Manager",
    "systemsettings": "Settings",
    "consent": "User Account Control",
    "credentialuibroker": "Windows Security",
    "1password": "1Password",
    "bitwarden": "Bitwarden",
    "keepass": "KeePass",
    "keepassxc": "KeePassXC",
    "devenv": "Visual Studio",
}

_MCP_RISKY_RE = re.compile(
    r"(?:^|_)(send|delete|remove|destroy|erase|wipe|drop|purge|truncate|pay|"
    r"purchase|buy|charge|transfer|withdraw|refund|publish|post|tweet|reply|"
    r"forward|invite|share|cancel|revoke|unsubscribe|deploy|kill|terminate)(?:_|$)",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:sk|rk|pk|vck)[-_](?:ant-|proj-|or-|svcacct-)?[A-Za-z0-9_-]{8,}"), "<key>"),
    (re.compile(r"\bxai-[A-Za-z0-9_-]{16,}"), "<key>"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "<key>"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "<key>"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}"), "<token>"),
    (re.compile(r"\b(Bearer|Basic|Token|ApiKey|API-Key|OAuth|Digest)\s+[A-Za-z0-9._~+/=-]{6,}", re.IGNORECASE), r"\1 <token>"),
    (re.compile(r"([?&;](?:key|token|access[_-]?token|refresh[_-]?token|api[_-]?key|apikey|code|sig|signature|secret)=)[^&\s\"'<>]+", re.IGNORECASE), r"\1<redacted>"),
    (re.compile(r'("(?:[A-Za-z_]*(?:key|token|secret|password)[A-Za-z_]*)"\s*:\s*)"[^"]{6,}"', re.IGNORECASE), r'\1"<redacted>"'),
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ENV_SECRET_SUFFIXES = ("_API_KEY", "_KEY", "_TOKEN", "_SECRET")


def normalize_for_deny(text: str) -> str:
    """Undo common shell obfuscation ($IFS, backslash escapes) for deny-check only."""
    out = re.sub(r"\$\{IFS\}|\$IFS", " ", str(text or ""))
    return re.sub(r"\\(?=[A-Za-z0-9])", "", out)


def check_windows_shell_text(text: str) -> dict[str, str]:
    """Block dangerous Windows shell commands without flagging ordinary prose."""
    cleaned = normalize_for_deny(text)
    m = WINDOWS_DENY_TEXT_RE.search(cleaned)
    if m:
        return {"level": BLOCK, "reason": f"Blocked dangerous Windows command fragment: {m.group(0).strip()[:40]}"}
    return {"level": SAFE, "reason": ""}


def is_global_shortcut(keys: Iterable[str], platform: str = "windows") -> bool:
    """Return True for OS-level shortcuts that escape a background-targeted app."""
    norm_keys = frozenset(
        k.lower().removeprefix("right") if k.lower().startswith("right") and k.lower() != "right" else k.lower()
        for k in keys
    )
    if platform == "windows":
        return norm_keys in WINDOWS_GLOBAL_COMBOS
    return False


def redact_env_secrets(text: str, extra: Iterable[str] = ()) -> str:
    """Replace actual values of *_API_KEY/*_KEY/*_TOKEN/*_SECRET env vars (longest first)."""
    out = str(text or "")
    if not out:
        return out
    env_vals = {
        v for k, v in os.environ.items()
        if k.upper().endswith(_ENV_SECRET_SUFFIXES) and len(v) >= 8
    }
    all_vals = sorted({*env_vals, *(str(x) for x in extra if x and len(str(x)) >= 8)}, key=len, reverse=True)
    for secret in all_vals:
        if secret in out:
            out = out.replace(secret, "<redacted>")
    return redact_keys(out)


def _matches_any(paths: Iterable[str], home: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    for a in paths:
        r = _rel(a, home)
        if any(pat.search(r) or pat.search(a) for pat in patterns):
            return True
    return False


def in_read_only(
    path: str | os.PathLike[str],
    home: str | os.PathLike[str],
    read_only: Iterable[str | os.PathLike[str]] = (),
) -> bool:
    """Return True if `path` (following symlinks, case-folded) is inside any read-only folder."""
    ro_list = [d for d in read_only if d]
    if not ro_list:
        return False
    h = _slash(home)
    candidates = [c.lower() for c in _both_of(_norm(path, h))]
    for d in ro_list:
        nd = _norm(d, h)
        roots = [r.lower() for r in _both_of(nd)]
        if any(c == r or c.startswith(r + "/") for c in candidates for r in roots):
            return True
    return False


def check_read(
    path: str | os.PathLike[str],
    home: str | os.PathLike[str],
    *,
    recursive: bool = False,
) -> dict[str, str]:
    h = _slash(home)
    abs_path = _norm(path, h)
    all_paths = _both_of(abs_path)
    if _matches_any(all_paths, h, _SECRET_PATTERNS):
        return {"level": BLOCK, "reason": f"{path} holds passwords or keys, so I never read it.", "path": abs_path}
    if _matches_any(all_paths, h, _PRIVATE_PATTERNS):
        return {"level": BLOCK, "reason": f"{path} is another app's private data.", "path": abs_path}
    if recursive:
        norm_h = _norm(h, h).lower()
        low = abs_path.lower()
        if low in {norm_h, "/", f"{norm_h}/appdata", f"{norm_h}/library"} or re.match(r"^[a-z]:/?$", low):
            return {"level": BLOCK, "reason": f"Recursive search over {path} is too broad; pick a specific folder.", "path": abs_path}
    return {"level": SAFE, "reason": "", "path": abs_path}


def check_write(
    path: str | os.PathLike[str],
    home: str | os.PathLike[str],
    *,
    exists: bool = False,
    own: str | None = None,
    read_only: Iterable[str | os.PathLike[str]] = (),
) -> dict[str, str]:
    h = _slash(home)
    abs_path = _norm(path, h)
    all_paths = _both_of(abs_path)
    if in_read_only(abs_path, h, read_only):
        return {"level": BLOCK, "reason": READ_ONLY_REASON, "path": abs_path}
    if _matches_any(all_paths, h, _SECRET_PATTERNS + _NO_WRITE_PATTERNS):
        return {"level": BLOCK, "reason": f"{path} is a protected file, so I will not write to it.", "path": abs_path}
    home_roots = [r.lower() for r in _both_of(_norm(h, h))]
    tmp_prefixes = ("/tmp/", "/private/tmp/")
    if not all(
        any(a.lower().startswith(hr + "/") for hr in home_roots) or a.lower().startswith(tmp_prefixes)
        for a in all_paths
    ):
        return {"level": BLOCK, "reason": f"Writes are restricted inside your home folder, not {path}.", "path": abs_path}
    if exists and own:
        own_roots = [r.lower() for r in _both_of(_norm(own, h))]
        if all(any(a.lower() == o or a.lower().startswith(o + "/") for o in own_roots) for a in all_paths):
            return {"level": SAFE, "reason": "", "path": abs_path}
    if exists:
        return {"level": ASK, "reason": f"Overwrite {_rel(abs_path, h) or abs_path}?", "path": abs_path}
    return {"level": SAFE, "reason": "", "path": abs_path}


def is_risky_click(label: str | None) -> bool:
    return bool(_RISKY_CLICK_RE.search(str(label or "")))


def risky_kind(label: str | None) -> str | None:
    m = _RISKY_CLICK_RE.search(str(label or ""))
    if not m:
        return None
    val = m.group(1) or m.group(0)
    return re.sub(r"\s+", " ", val.lower())


def hands_off(exe: str | None) -> str | None:
    """Return friendly app name if Arani must never type/click inside this executable."""
    name = PurePosixPath(_slash(exe).lower()).name
    if name.endswith(".exe"):
        name = name[:-4]
    return _HANDS_OFF_EXES.get(name)


def is_private_address(ip: str | None) -> bool:
    """Return True if an IP literal is loopback, private, link-local, multicast, or reserved."""
    raw = str(ip or "").strip().strip("[]").split("%", 1)[0]
    if not raw:
        return False
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def check_url(url: str, *, resolve_dns: bool = False) -> dict[str, str]:
    """Allow only public http(s) URLs without embedded credentials."""
    try:
        parsed = urlparse(str(url))
    except Exception:
        return {"level": BLOCK, "reason": "That is not a valid URL."}
    if parsed.scheme not in {"http", "https"}:
        return {"level": BLOCK, "reason": "Only http and https URLs are allowed."}
    if parsed.username or parsed.password:
        return {"level": BLOCK, "reason": "URLs with embedded credentials are blocked."}
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return {"level": BLOCK, "reason": "URL is missing a hostname."}
    if host == "localhost" or host.endswith((".local", ".internal")) or is_private_address(host):
        return {"level": BLOCK, "reason": f"{host} is on your local computer or private network."}
    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, None)
            for info in infos:
                if is_private_address(info[4][0]):
                    return {"level": BLOCK, "reason": f"{host} resolves to a private or loopback address."}
        except OSError:
            pass
    return {"level": SAFE, "reason": ""}


def check_mcp_call(name: str, annotations: dict[str, Any] | None = None) -> dict[str, Any]:
    """Classify an MCP tool invocation; destructive/risky names always require explicit confirmation."""
    ann = annotations or {}
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name or ""))
    snake = re.sub(r"[^a-z0-9]+", "_", snake).lower().strip("_")
    if ann.get("destructiveHint") is True or _MCP_RISKY_RE.search(snake):
        return {"level": ASK, "reason": "It can change, send, or delete things.", "always": True}
    if ann.get("readOnlyHint") is True:
        return {"level": SAFE, "reason": "", "always": False}
    return {"level": ASK, "reason": "The server does not mark this tool as read-only.", "always": False}


def redact_args(tool_name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """Replace typed text or written file contents with length placeholders for logs."""
    data = dict(args or {})

    def _len(v: Any) -> str:
        return f"[{len(str(v or ''))} chars]"

    if tool_name in {"write_file", "safe_write_file"} and "content" in data:
        data["content"] = _len(data["content"])
    elif tool_name in {"keyboard_type", "type_text"} and "text" in data:
        data["text"] = _len(data["text"])
    elif tool_name == "use_connection" and "args" in data:
        data["args"] = _len(data["args"])
    elif tool_name == "save_skill" and "steps" in data:
        data["steps"] = _len(data["steps"])
    elif tool_name == "schedule_job" and "brief" in data:
        data["brief"] = _len(data["brief"])
    return data


def redact_keys(text: str) -> str:
    """Scrub API keys, JWTs, Bearer/Basic tokens, and secret query/JSON fields."""
    out = str(text or "")
    for pat, repl in _SECRET_VALUE_PATTERNS:
        out = pat.sub(repl, out)
    return out


def redact_secrets(text: str, *, home: str | None = None, user: str | None = None) -> str:
    """Scrub keys, tokens, emails, home folder path, and OS username."""
    out = redact_keys(text)
    if home and len(home) > 3:
        variants = {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}
        for v in variants:
            out = re.sub(re.escape(v), "~", out, flags=re.IGNORECASE)
    out = _EMAIL_RE.sub("<email>", out)
    if user and len(user) > 2:
        out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])", "<user>", out, flags=re.IGNORECASE)
    return out


def scrub_config(value: Any, key: str = "") -> Any:
    """Recursively redact sensitive keys/tokens/emails inside config dictionaries."""
    if isinstance(value, list):
        return [scrub_config(v, key) for v in value]
    if isinstance(value, dict):
        return {k: scrub_config(v, str(k)) for k, v in value.items()}
    if (
        isinstance(value, str)
        and re.search(r"key|token|secret|password|auth|cookie|name$|email", key, re.IGNORECASE)
        and not re.match(r"^keys?$", key, re.IGNORECASE)
    ):
        return "<redacted>" if value else ""
    return value
