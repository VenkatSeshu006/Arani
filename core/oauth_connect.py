"""RFC 8252 native-app OAuth 2.0 + PKCE (S256) browser connect flow (Python stdlib only)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import threading
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse
import urllib.request
import webbrowser

from core.env_setup import save_env_var


@dataclass(frozen=True)
class OAuthProvider:
    name: str
    auth_url: str
    token_url: str
    scopes: tuple[str, ...]
    client_id_env: str
    client_secret_env: str
    token_env: str
    refresh_token_env: str | None
    console_url: str
    extra_auth_params: tuple[tuple[str, str], ...] = ()


OAUTH_PROVIDERS: dict[str, OAuthProvider] = {
    "gmail": OAuthProvider(
        name="Gmail",
        auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scopes=(
            "https://www.googleapis.com/auth/gmail.readonly",
        ),
        client_id_env="GOOGLE_OAUTH_CLIENT_ID",
        client_secret_env="GOOGLE_OAUTH_CLIENT_SECRET",
        token_env="ARANI_GMAIL_ACCESS_TOKEN",
        refresh_token_env="ARANI_GMAIL_REFRESH_TOKEN",
        console_url="https://console.cloud.google.com/apis/credentials",
        extra_auth_params=(("access_type", "offline"), ("prompt", "consent")),
    ),
    "google": OAuthProvider(
        name="Google Workspace",
        auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scopes=(
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/calendar",
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/userinfo.email",
        ),
        client_id_env="GOOGLE_OAUTH_CLIENT_ID",
        client_secret_env="GOOGLE_OAUTH_CLIENT_SECRET",
        token_env="ARANI_GMAIL_ACCESS_TOKEN",
        refresh_token_env="ARANI_GMAIL_REFRESH_TOKEN",
        console_url="https://console.cloud.google.com/apis/credentials",
        extra_auth_params=(("access_type", "offline"), ("prompt", "consent")),
    ),
    "gcal": OAuthProvider(
        name="Google Calendar",
        auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scopes=("https://www.googleapis.com/auth/calendar",),
        client_id_env="GOOGLE_OAUTH_CLIENT_ID",
        client_secret_env="GOOGLE_OAUTH_CLIENT_SECRET",
        token_env="ARANI_GCAL_TOKEN",
        refresh_token_env="ARANI_GCAL_REFRESH_TOKEN",
        console_url="https://console.cloud.google.com/apis/credentials",
        extra_auth_params=(("access_type", "offline"), ("prompt", "consent")),
    ),
    "github": OAuthProvider(
        name="GitHub",
        auth_url="https://github.com/login/oauth/authorize",
        token_url="https://github.com/login/oauth/access_token",
        scopes=("repo", "read:user"),
        client_id_env="GITHUB_OAUTH_CLIENT_ID",
        client_secret_env="GITHUB_OAUTH_CLIENT_SECRET",
        token_env="GITHUB_TOKEN",
        refresh_token_env=None,
        console_url="https://github.com/settings/developers",
    ),
    "notion": OAuthProvider(
        name="Notion",
        auth_url="https://api.notion.com/v1/oauth/authorize",
        token_url="https://api.notion.com/v1/oauth/token",
        scopes=(),
        client_id_env="NOTION_OAUTH_CLIENT_ID",
        client_secret_env="NOTION_OAUTH_CLIENT_SECRET",
        token_env="NOTION_API_KEY",
        refresh_token_env=None,
        console_url="https://www.notion.so/profile/integrations",
        extra_auth_params=(("owner", "user"),),
    ),
}


def generate_pkce_pair() -> tuple[str, str]:
    """Return (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_auth_url(
    provider: OAuthProvider,
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    params: dict[str, str] = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if provider.scopes:
        params["scope"] = " ".join(provider.scopes)
    for k, v in provider.extra_auth_params:
        params[k] = v
    return f"{provider.auth_url}?{urlencode(params)}"


def exchange_code_for_token(
    provider: OAuthProvider,
    *,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    client_id: str,
    client_secret: str = "",
) -> dict[str, Any]:
    """Exchange authorization code for access (and optional refresh) tokens."""
    headers = {"Accept": "application/json"}
    if provider.name == "Notion":
        basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
        headers["Authorization"] = f"Basic {basic}"
        headers["Content-Type"] = "application/json"
        data = json.dumps({
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        }).encode("utf-8")
    else:
        form = {
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code_verifier": code_verifier,
        }
        if client_secret:
            form["client_secret"] = client_secret
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = urlencode(form).encode("utf-8")

    req = urllib.request.Request(provider.token_url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def google_client():
    """Use local desktop registration. Never take endpoints from a downloaded file."""
    cid = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    if cid:
        return cid, secret
    path = Path.home() / ".arani" / "google-client.json"
    try:
        app = json.loads(path.read_text(encoding="utf-8-sig"))["installed"]
        cid = app["client_id"].strip()
        if cid.endswith(".apps.googleusercontent.com"):
            return cid, app.get("client_secret", "").strip()
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        pass
    return "", ""


def start_browser_oauth(
    service: str,
    arani_root: str | Path,
    *,
    client_id: str = "",
    client_secret: str = "",
    timeout_seconds: int = 180,
    open_browser: bool = True,
) -> dict[str, Any]:
    """Run a 1-click browser OAuth 2.0 + PKCE login with a loopback callback and save tokens to `.env`."""
    key = str(service or "").strip().lower()
    provider = OAUTH_PROVIDERS.get(key)
    if provider is None:
        return {"ok": False, "error": f"No OAuth provider configured for '{service}'."}

    cid = (client_id or os.environ.get(provider.client_id_env, "")).strip()
    csec = (client_secret if client_id else os.environ.get(provider.client_secret_env, "")).strip()
    if not cid and provider.client_id_env == "GOOGLE_OAUTH_CLIENT_ID":
        cid, csec = google_client()
    if not cid:
        return {
            "ok": False,
            "needs_client_id": True,
            "provider": provider.name,
            "client_id_env": provider.client_id_env,
            "client_secret_env": provider.client_secret_env,
            "console_url": provider.console_url,
            "guide": (
                f"To enable 1-click browser sign-in for {provider.name}:\n"
                f"1. Create a Desktop/OAuth app at {provider.console_url} (redirect URI: http://127.0.0.1).\n"
                f"2. Save `{provider.client_id_env}` (and `{provider.client_secret_env}` if provided) in `.env`.\n"
                f"3. Run `/connect {key}` again — Arani will open your browser for 1-click sign-in."
            ),
        }

    state = secrets.token_urlsafe(24)
    verifier, challenge = generate_pkce_pair()
    result_box: dict[str, str] = {}
    done = threading.Event()

    class _CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path != "/callback" or done.is_set():
                self.send_error(404)
                return
            qs = parse_qs(parsed.query)
            got_state = (qs.get("state") or [""])[0]
            if got_state != state:
                self.send_error(400, "Invalid sign-in state")
                return
            elif "error" in qs:
                result_box["error"] = "Authorization cancelled or denied."
                body = b"<h2>Sign-in cancelled or denied. You can close this tab.</h2>"
                self.send_response(400)
            else:
                result_box["code"] = (qs.get("code") or [""])[0]
                body = b"<h2>Authorization received. Return to Arani for the result.</h2>"
                self.send_response(200)
            done.set()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), _CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    auth_url = build_auth_url(
        provider,
        client_id=cid,
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=challenge,
    )

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if open_browser:
            if not webbrowser.open(auth_url, new=2):
                return {"ok": False, "error": "Could not open the system browser."}
        if not done.wait(timeout=max(5, int(timeout_seconds))):
            return {"ok": False, "error": "OAuth sign-in timed out. Start a new sign-in."}
    finally:
        server.shutdown()
        server.server_close()

    if result_box.get("error"):
        return {"ok": False, "error": result_box["error"]}
    code = result_box.get("code", "")
    if not code:
        return {"ok": False, "error": "No authorization code received."}

    try:
        token_data = exchange_code_for_token(
            provider,
            code=code,
            redirect_uri=redirect_uri,
            code_verifier=verifier,
            client_id=cid,
            client_secret=csec,
        )
    except Exception:
        return {"ok": False, "error": "Token exchange failed. Retry the connection."}

    access_token = str(token_data.get("access_token") or "").strip()
    if not access_token:
        return {"ok": False, "error": f"OAuth response did not include access_token: {token_data.get('error', 'unknown')}"}

    if client_id:
        save_env_var(Path(arani_root), provider.client_id_env, cid)
        save_env_var(Path(arani_root), provider.client_secret_env, client_secret)
    save_env_var(Path(arani_root), provider.token_env, access_token)
    refresh_token = str(token_data.get("refresh_token") or "").strip()
    if provider.refresh_token_env and (refresh_token or os.getenv(provider.refresh_token_env)):
        save_env_var(Path(arani_root), provider.refresh_token_env, refresh_token)
    return {
        "ok": True,
        "provider": provider.name,
        "saved_env": provider.token_env,
        "has_refresh_token": bool(refresh_token),
    }
