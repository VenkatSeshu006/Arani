"""Scout social-profile lead generation wrapper for Arani (isolated venv, fail-closed)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
import subprocess
from typing import Any

SUPPORTED_PLATFORMS = {
    "instagram": "scrape_instagram",
    "tiktok": "scrape_tiktok",
    "linkedin": "scrape_linkedin",
    "github": "scrape_github",
    "youtube": "scrape_youtube",
    "twitch": "scrape_twitch",
    "linktree": "scrape_linktree",
    "pinterest": "scrape_pinterest",
}


_PLATFORM = "|".join(SUPPORTED_PLATFORMS)
_HANDLE = r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,99}"
_SITES = {"github.com": "github", "instagram.com": "instagram", "youtube.com/@": "youtube",
          "tiktok.com/@": "tiktok", "linkedin.com/in/": "linkedin", "twitch.tv": "twitch",
          "linktr.ee": "linktree", "pinterest.com": "pinterest"}


def profile_query(text):
    """Only direct single-profile requests. Leave general search and compound tasks alone."""
    query = " ".join(text.split()).rstrip("?.!")
    query = re.sub(r"^(?:please |can you |could you |use scout to )*", "", query, flags=re.I)
    query = re.sub(r"^(?:look up|lookup|show(?: me)?|find|get|fetch|summari[sz]e|check|who is|scout|scrape) (?:the )?(?:public )?", "", query, flags=re.I)
    for site, platform in _SITES.items():
        prefix = site if "/" in site else site + "/"
        match = re.fullmatch(r"https?://(?:www\.)?" + re.escape(prefix) + rf"({_HANDLE})/?", query, re.I)
        if match:
            return platform, match[1]
    match = re.fullmatch(rf"({_PLATFORM}) (?:profile|channel|user)(?: for| of|:)? @?({_HANDLE})", query, re.I)
    if not match:
        match = re.fullmatch(rf"({_PLATFORM}) @({_HANDLE})", query, re.I)
    if match:
        return match[1].lower(), match[2]
    match = re.fullmatch(rf"@?({_HANDLE})(?:'s)? (?:public )?({_PLATFORM}) (?:profile|channel)", query, re.I)
    if not match:
        match = re.fullmatch(rf"@?({_HANDLE}) on ({_PLATFORM})", query, re.I)
    if match and match[1].lower() not in {"my", "your", "the", "a", "me", "someone", "search", "trending"}:
        return match[2].lower(), match[1]
    return None


def profile_reply(text, config, root, registry=None):
    target = profile_query(text)
    if not target:
        return None
    platform, username = target
    result = {"intent": "QUESTION", "source_label": "Scout", "status": "incomplete",
              "answer": "Scout is unavailable. Check the plugin and network settings."}
    if (config.get("security") or {}).get("allow_network") is not True:
        return result
    if registry is None:
        from tools.arani_tools import build_registry
        workspace = (config.get("workspace") or {}).get("root") or str(Path(root) / "workspace/projects")
        registry = build_registry(workspace_root=workspace, config=config)
    tool = "scout_scrape_profile"
    if tool not in getattr(registry, "plugin_status", {}).get("scout", {}).get("tools", []):
        return result
    args = {"platform": platform, "username": username}
    data = registry.execute(tool, args)
    result["tool_calls"] = [{"tool": tool, "arguments": args, "success": data["success"]}]
    if not data["success"]:
        return dict(result, answer=data["error"])
    profile = data["profile"]
    label = {"github": "GitHub", "linkedin": "LinkedIn", "youtube": "YouTube", "tiktok": "TikTok"}.get(platform, platform.title())
    lines = [f"{label} @{username}"]
    for key in ("full_name", "name", "bio", "description", "company", "follower_count",
                "following_count", "public_repos", "subscriber_count", "profile_url"):
        value = profile.get(key)
        if value is not None and value != "":
            value = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(value))
            lines.append(f"{key.replace('_', ' ').capitalize()}: " + " ".join(str(value).split())[:400])
    return dict(result, answer="\n\n".join(lines), status="completed", content_is_untrusted=True)


class ScoutTools:
    """Invoke Scout scrapers inside integrations/Scout/.venv without polluting Arani's venv."""

    def __init__(self, scout_dir: str | Path | None = None):
        root = Path(__file__).resolve().parents[2]
        self.scout_dir = Path(scout_dir) if scout_dir else (root / "integrations" / "Scout")

    def _python_exe(self) -> Path | None:
        exe = self.scout_dir / ".venv" / "Scripts" / "python.exe"
        if os.name != "nt":
            exe = self.scout_dir / ".venv/bin/python"
        return exe if exe.is_file() and (self.scout_dir / "app/scrapers/__init__.py").is_file() else None

    def scout_scrape_profile(self, platform: str, username: str) -> dict[str, Any]:
        """Scrape a public social profile via Scout (Instagram, TikTok, LinkedIn, GitHub, YouTube, Twitch, Linktree, Pinterest)."""
        plat = str(platform or "").strip().lower()
        if plat not in SUPPORTED_PLATFORMS:
            raise ValueError(f"Unsupported platform '{platform}'. Supported: {', '.join(SUPPORTED_PLATFORMS)}")
        clean_user = str(username or "").strip()
        clean_user = clean_user.removeprefix("@")
        if not re.fullmatch(_HANDLE, clean_user):
            raise ValueError("Invalid username.")

        py_exe = self._python_exe()
        if py_exe is None:
            return {"success": False, "error": "Scout .venv is not installed."}

        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "SCOUT_PROXY",
            "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE"}}
        if plat == "linkedin":
            if not os.environ.get("LINKEDIN_COOKIE"):
                return {"success": False, "error": "Scout needs LINKEDIN_COOKIE for LinkedIn profiles."}
            env["LINKEDIN_COOKIE"] = os.environ["LINKEDIN_COOKIE"]
        env["ARANI_SCOUT_FN"] = SUPPORTED_PLATFORMS[plat]
        env["ARANI_SCOUT_TARGET"] = clean_user
        runner = (
            "import json, os, sys; "
            "from app import scrapers; "
            "fn = getattr(scrapers, os.environ['ARANI_SCOUT_FN']); "
            "res = fn(os.environ['ARANI_SCOUT_TARGET']); "
            "print(json.dumps(res, default=str))"
        )
        try:
            proc = subprocess.run(
                [str(py_exe), "-c", runner],
                cwd=str(self.scout_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {"success": False, "error": "Scout could not start or timed out."}
        stdout = (proc.stdout or "").strip()
        if proc.returncode != 0:
            return {
                "success": False,
                "platform": plat,
                "username": clean_user,
                "error": f"Scout failed (exit {proc.returncode}). Check its isolated environment.",
            }
        last_line = stdout.splitlines()[-1] if stdout else "{}"
        try:
            data = json.loads(last_line)
        except json.JSONDecodeError:
            data = None
        fields = ("username", "profile_url", "full_name", "name", "bio")
        if (not isinstance(data, dict) or not any(data.get(k) for k in fields)
                or data.get("error") or data.get("success") is False):
            return {"success": False, "error": f"Scout returned no usable {plat} profile for @{clean_user}. Check the handle or try again later."}
        return {
            "success": True,
            "platform": plat,
            "username": clean_user,
            "profile": data,
            "content_is_untrusted": True,
        }
