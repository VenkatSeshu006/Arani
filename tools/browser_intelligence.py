"""
Arani Browser Intelligence.
Controlled JavaScript rendering using Playwright Chromium or Firefox.
External page content is untrusted.
"""

from pathlib import Path
import os
import shutil
import subprocess
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from tools.web_intelligence import WebIntelligence


class BrowserIntelligence:
    MAX_TEXT_CHARS = 20000
    MAX_REQUESTS = 150
    TIMEOUT_MS = 20000

    def __init__(self, web_intelligence=None, obscura_path: str | Path | None = None):
        self.web = web_intelligence or WebIntelligence()
        self._obscura_path = Path(obscura_path) if obscura_path else None

    def _find_obscura(self) -> str | None:
        if self._obscura_path and self._obscura_path.is_file():
            return str(self._obscura_path)
        repo_bin = Path(__file__).resolve().parents[1] / "bin" / "obscura.exe"
        if repo_bin.is_file():
            return str(repo_bin)
        return shutil.which("obscura")

    def _render_obscura(self, url: str) -> dict:
        exe = self._find_obscura()
        if not exe:
            return {"success": False, "url": url, "browser": "obscura", "error": "Obscura binary not found."}
        try:
            proc = subprocess.run(
                [exe, "fetch", "--dump", "markdown", "--timeout", "20", "--quiet", url],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=25,
                check=False,
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()[:400]
                return {"success": False, "url": url, "browser": "obscura", "error": detail or f"Obscura exited {proc.returncode}"}
            text = " ".join((proc.stdout or "").split())
            return {
                "success": True,
                "browser": "obscura",
                "title": "",
                "url": url,
                "metadata": [],
                "content": text[: self.MAX_TEXT_CHARS],
                "content_length": len(text),
                "truncated": len(text) > self.MAX_TEXT_CHARS,
                "blocked_request_count": 0,
                "blocked_requests": [],
                "content_is_untrusted": True,
            }
        except Exception as exc:
            return {"success": False, "url": url, "browser": "obscura", "error": f"{type(exc).__name__}: {exc}"}

    @staticmethod
    def browseros_path():
        for key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            if base := os.environ.get(key):
                for brand in ("BrowserClaw", "BrowserOS"):
                    path = Path(base) / brand / "Application" / "chrome.exe"
                    if path.is_file():
                        return str(path)
        return None

    def render_webpage(self, url: str, browser: str = "auto") -> dict:
        """Prefer an isolated BrowserOS instance when installed."""
        browser = (browser or "auto").strip().lower()
        if browser != "auto":
            return self._render_webpage(url, browser)
        if self.browseros_path():
            result = self._render_webpage(url, "browseros")
            if not result.get("launch_failed"):
                return result
        return self._render_webpage(url, "chromium")

    def _render_webpage(self, url: str, browser: str) -> dict:
        if browser not in ("obscura", "chromium", "firefox", "browseros"):
            return {
                "success": False,
                "url": url,
                "error": "Browser must be chromium or firefox (or obscura or browseros).",
            }

        initial_safety = self.web.inspect_url_safety(url)
        if not initial_safety.get("safe"):
            return {
                "success": False,
                "url": url,
                "error": initial_safety.get("reason", "URL blocked."),
            }

        if browser == "obscura":
            return self._render_obscura(url)

        browser_instance = None
        context = None

        try:
            with sync_playwright() as p:
                if browser == "browseros":
                    executable = self.browseros_path()
                    if executable is None:
                        return {"success": False, "browser": browser, "error": "BrowserOS is not installed."}
                    browser_instance = p.chromium.launch(
                        executable_path=executable, headless=True, chromium_sandbox=True,
                        timeout=self.TIMEOUT_MS, args=["--no-first-run", "--disable-sync"])
                else:
                    engine = p.chromium if browser == "chromium" else p.firefox
                    browser_instance = engine.launch(headless=True)
                context = browser_instance.new_context(
                    accept_downloads=False,
                    java_script_enabled=True,
                    service_workers="block",
                )
                page = context.new_page()

                blocked_requests = []
                request_count = 0

                def request_filter(route):
                    nonlocal request_count
                    request_count += 1
                    request = route.request
                    target_url = request.url

                    if request_count > self.MAX_REQUESTS:
                        blocked_requests.append({
                            "url": target_url,
                            "reason": "Request limit exceeded.",
                        })
                        route.abort()
                        return

                    check = self.web.inspect_url_safety(target_url)
                    if not check.get("safe"):
                        blocked_requests.append({
                            "url": target_url,
                            "reason": check.get("reason", "Blocked by URL policy."),
                        })
                        route.abort()
                        return

                    route.continue_()

                page.route("**/*", request_filter)

                def websocket_filter(websocket):
                    blocked_requests.append({
                        "url": websocket.url,
                        "reason": "WebSocket connections are disabled in Arani.",
                    })
                    websocket.close(
                        code=1008,
                        reason="WebSocket connections disabled by Arani.",
                    )

                page.route_web_socket("**/*", websocket_filter)

                page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=self.TIMEOUT_MS,
                )

                # Allow a short period for client-side rendering.
                page.wait_for_timeout(1000)

                title = page.title()[:500]
                final_url = page.url

                final_safety = self.web.inspect_url_safety(final_url)
                if not final_safety.get("safe"):
                    return {
                        "success": False,
                        "url": final_url,
                        "error": "Final browser URL failed validation.",
                    }

                metadata = page.locator("meta").evaluate_all(
                    """els => els.map(e => ({
                        name: e.getAttribute('name') || e.getAttribute('property') || '',
                        content: e.getAttribute('content') || ''
                    })).filter(x => x.name && x.content).slice(0, 40)"""
                )

                text = page.locator("body").inner_text(timeout=5000)
                text = " ".join(text.split())
                links = []
                if hasattr(page, "content") and hasattr(self.web, "extract_web_content"):
                    rendered = page.content()
                    if len(rendered) <= 2_000_000:
                        article = self.web.extract_web_content(rendered, full_text=True)
                        links = article.get("links", [])
                        if article.get("extractor") == "trafilatura":
                            text = article["content"]

                return {
                    "success": True,
                    "browser": browser,
                    "title": title,
                    "url": final_url,
                    "links": links,
                    "metadata": metadata,
                    "content": text[:self.MAX_TEXT_CHARS],
                    "content_length": len(text),
                    "truncated": len(text) > self.MAX_TEXT_CHARS,
                    "blocked_request_count": len(blocked_requests),
                    "blocked_requests": blocked_requests[:20],
                    "content_is_untrusted": True,
                }

        except Exception as exc:
            return {
                "success": False,
                "url": url,
                "browser": browser,
                "launch_failed": browser_instance is None,
                "error": f"{type(exc).__name__}: {exc}",
            }

        finally:
            if context is not None:
                try:
                    context.close()
                except Exception:
                    pass
            if browser_instance is not None:
                try:
                    browser_instance.close()
                except Exception:
                    pass
