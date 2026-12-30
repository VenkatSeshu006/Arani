"""
Arani Web Intelligence
Controlled web search, URL validation, webpage retrieval and content extraction.
"""

import http.client
import ipaddress
import re
import socket
import ssl
from urllib.parse import urlparse, urljoin, urlunparse

from bs4 import BeautifulSoup


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTP connection that dials a previously validated numeric address."""

    def __init__(self, hostname, port, address, timeout):
        super().__init__(hostname, port, timeout=timeout)
        self.address = address

    def connect(self):
        self.sock = socket.create_connection((self.address, self.port), self.timeout)
        peer = ipaddress.ip_address(self.sock.getpeername()[0])
        if str(peer) != self.address or not peer.is_global:
            self.sock.close()
            self.sock = None
            raise OSError("Connected peer did not match validated public address.")


class _PinnedHTTPSConnection(_PinnedHTTPConnection):
    def connect(self):
        super().connect()
        try:
            self.sock = ssl.create_default_context().wrap_socket(
                self.sock, server_hostname=self.host
            )
        except Exception:
            self.sock.close()
            self.sock = None
            raise


class WebIntelligence:
    MAX_CONTENT_CHARS = 20000
    MAX_RESPONSE_BYTES = 2_000_000
    MAX_REDIRECTS = 4
    TIMEOUT = 10

    USER_AGENT = "AraniResearch/0.1 (controlled web research)"

    def inspect_url_safety(self, url: str) -> dict:
        try:
            parsed = urlparse(url)

            if parsed.scheme not in ("http", "https"):
                return {"safe": False, "reason": "Only HTTP and HTTPS URLs are permitted."}

            if not parsed.hostname:
                return {"safe": False, "reason": "URL hostname is missing."}

            try:
                parsed.port
            except ValueError:
                return {"safe": False, "reason": "URL port is invalid."}

            if parsed.username or parsed.password:
                return {"safe": False, "reason": "URLs containing credentials are prohibited."}

            hostname = parsed.hostname.lower().rstrip(".")

            if hostname == "localhost" or hostname.endswith(".localhost"):
                return {"safe": False, "reason": "Localhost addresses are blocked."}

            if parsed.port not in (None, 80, 443):
                return {"safe": False, "reason": f"Non-standard port blocked: {parsed.port}"}

            if any(part.startswith("xn--") for part in hostname.split(".")):
                return {"safe": False, "phishing_risk": True, "reason": f"Punycode/IDN homograph hostname blocked: {hostname}"}

            _suspicious_tlds = (".tk", ".ml", ".ga", ".cf", ".gq", ".zip", ".mov")
            if hostname.endswith(_suspicious_tlds):
                return {"safe": False, "phishing_risk": True, "reason": f"High-risk phishing TLD blocked: {hostname}"}

            if hostname.count(".") >= 3 and re.search(r"\b(?:login|signin|verify|wallet|password|bank|paypal|google|microsoft|apple|amazon)\b", hostname):
                return {"safe": False, "phishing_risk": True, "reason": f"Suspected brand-impersonation/phishing subdomain blocked: {hostname}"}

            try:
                addresses = [ipaddress.ip_address(hostname)]
            except ValueError:
                try:
                    resolved = socket.getaddrinfo(
                        hostname, None, type=socket.SOCK_STREAM
                    )
                    addresses = list({
                        ipaddress.ip_address(item[4][0])
                        for item in resolved
                    })
                except (socket.gaierror, OSError):
                    return {"safe": False, "reason": "Hostname resolution failed."}

            if not addresses:
                return {"safe": False, "reason": "No IP addresses resolved."}

            for address in addresses:
                if not address.is_global:
                    return {
                        "safe": False,
                        "reason": f"Non-public network address blocked: {address}",
                    }

            return {
                "safe": True,
                "reason": "URL passed basic public-network validation.",
                "hostname": hostname,
                "addresses": [str(address) for address in addresses],
            }

        except Exception as exc:
            return {"safe": False, "reason": f"URL validation error: {exc}"}

    @staticmethod
    def extract_web_content(html: str, *, full_text: bool = False) -> dict:
        if not isinstance(html, str):
            return {"success": False, "error": "HTML input must be a string."}

        soup = BeautifulSoup(html, "html.parser")

        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        links = [node["href"] for node in soup.find_all("a", href=True, limit=200)
                 if len(node["href"]) <= 2048]
        article = None
        try:
            from trafilatura import bare_extraction
            article = bare_extraction(html, with_metadata=True, include_comments=False,
                                      include_tables=True, fast=True)
        except Exception:
            pass  # Malformed markup should still have a readable plain-text fallback.

        for element in soup([
            "script", "style", "noscript", "svg", "iframe",
            "nav", "footer", "header", "form"
        ]):
            element.decompose()

        text = soup.get_text(" ", strip=True)
        main = getattr(article, "text", "") or ""
        use_main = len(main.strip()) >= 80
        text = " ".join((main if use_main else text).split())
        metadata = {key: str(value)[:500] for key in ("author", "date", "sitename", "description")
                    if (value := getattr(article, key, None))}
        title = title or getattr(article, "title", "") or ""

        return {
            "metadata": metadata,
            "extractor": "trafilatura" if use_main else "beautifulsoup",
            "links": links,
            "content_is_untrusted": True,
            "success": True,
            "title": title[:500],
            "content": text if full_text else text[:WebIntelligence.MAX_CONTENT_CHARS],
            "content_length": len(text),
            "truncated": not full_text and len(text) > WebIntelligence.MAX_CONTENT_CHARS,
        }

    def _pinned_request(self, url, addresses):
        parsed = urlparse(url)
        hostname = parsed.hostname
        if ":" not in hostname:
            hostname = hostname.encode("idna").decode("ascii")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = urlunparse(("", "", parsed.path or "/", parsed.params, parsed.query, ""))
        connection_type = _PinnedHTTPSConnection if parsed.scheme == "https" else _PinnedHTTPConnection
        last_error = None
        for address in addresses:
            connection = connection_type(hostname, port, address, timeout=self.TIMEOUT)
            try:
                host_header = f"[{hostname}]" if ":" in hostname else hostname
                if parsed.port:
                    host_header += f":{parsed.port}"
                connection.request("GET", path, headers={
                    "Host": host_header,
                    "User-Agent": self.USER_AGENT,
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                })
                return connection, connection.getresponse()
            except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
                last_error = exc
                connection.close()
        raise OSError(str(last_error or "No validated addresses available."))

    def fetch_webpage(self, url: str, full_text: bool = False, *, crawl=False) -> dict:
        safety = self.inspect_url_safety(url)

        if not safety["safe"]:
            return {"success": False, "url": url, "error": safety["reason"]}

        current_url = url

        try:
            for redirect_count in range(self.MAX_REDIRECTS + 1):
                safety = self.inspect_url_safety(current_url)

                if not safety["safe"]:
                    return {
                        "success": False,
                        "url": current_url,
                        "error": f"Redirect blocked: {safety['reason']}",
                    }

                connection, response = self._pinned_request(
                    current_url, safety.get("addresses", [])
                )

                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    response.close()
                    connection.close()

                    if not location:
                        return {
                            "success": False,
                            "url": current_url,
                            "error": "Redirect missing Location header.",
                        }

                    if redirect_count >= self.MAX_REDIRECTS:
                        return {
                            "success": False,
                            "url": current_url,
                            "error": "Maximum redirect count exceeded.",
                        }

                    current_url = urljoin(current_url, location)
                    if crawl and urlparse(current_url)[:2] != urlparse(url)[:2]:
                        return {"success": False, "url": url, "error": "Cross-origin crawl redirect blocked."}
                    continue

                if response.status != 200:
                    status = response.status
                    response.close()
                    connection.close()
                    return {
                        "success": False,
                        "url": current_url,
                        "error": f"HTTP status {status}",
                    }

                content_type = response.getheader("Content-Type", "").lower()

                mime = content_type.partition(";")[0].strip()
                path = urlparse(current_url).path
                control = crawl and (
                    (path == "/robots.txt" and mime == "text/plain")
                    or (path == "/sitemap.xml" and mime in {"application/xml", "text/xml"})
                )
                if not control and mime != "text/html":
                    response.close()
                    connection.close()
                    return {
                        "success": False,
                        "url": current_url,
                        "error": "Only HTML pages are permitted.",
                    }

                content_length = response.getheader("Content-Length")
                if content_length:
                    try:
                        if int(content_length) > self.MAX_RESPONSE_BYTES:
                            response.close()
                            connection.close()
                            return {
                                "success": False,
                                "url": current_url,
                                "error": "Response exceeded maximum allowed size.",
                            }
                    except ValueError:
                        response.close()
                        connection.close()
                        return {
                            "success": False,
                            "url": current_url,
                            "error": "Invalid Content-Length header.",
                        }

                chunks = []
                total_bytes = 0

                while True:
                    chunk = response.read(16384)
                    if not chunk:
                        break
                    total_bytes += len(chunk)

                    if total_bytes > self.MAX_RESPONSE_BYTES:
                        response.close()
                        connection.close()
                        return {
                            "success": False,
                            "url": current_url,
                            "error": "Response exceeded maximum allowed size.",
                        }

                    chunks.append(chunk)

                response.close()
                connection.close()

                html = b"".join(chunks).decode("utf-8", errors="replace")
                if control:
                    return {"success": True, "url": current_url, "content": html.lstrip("\ufeff"),
                            "content_is_untrusted": True, "control": True}
                extracted = self.extract_web_content(html, full_text=full_text)

                if not crawl:
                    extracted.pop("links", None)
                return {**extracted, "url": current_url}

            return {"success": False, "url": url, "error": "Redirect handling failed."}

        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            return {"success": False, "url": current_url, "error": str(exc)}

    @staticmethod
    def _validate_search_result_url(url: str) -> bool:
        parsed = urlparse(url)
        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.hostname)
            and not parsed.username
            and not parsed.password
        )

    _SEARCH_PREFIX = re.compile(
        r"^\s*(?:(?:hey|hi|ok|okay|please|can\s+you|could\s+you|would\s+you)\s*,?\s*)*"
        r"(?:search(?:\s+(?:for|about|up))?|look\s+up|google|find\s+out(?:\s+about)?|research(?:\s+(?:for|about|on))?)\s+",
        re.IGNORECASE,
    )
    _FILLER = frozenset({
        "that", "has", "have", "with", "around", "about", "i", "want",
        "to", "know", "the", "a", "an", "is", "are", "of",
    })

    @classmethod
    def search_variants(cls, text: str) -> list[str]:
        core = cls._SEARCH_PREFIX.sub("", str(text or "")).strip(" ?.!")
        words = re.findall(r"[\w'.+-]+", core)
        short = " ".join(w for w in words if w.lower() not in cls._FILLER)[:120]
        return [v for v in dict.fromkeys([core, short]) if v]

    _RECENCY_CUE = re.compile(r"\b(?:today|latest|trending|recent|news|this\s+week|202[5-9])\b", re.IGNORECASE)

    def search_with_variants(self, query: str, max_results: int = 5) -> dict:
        variants = self.search_variants(query) or [query]
        last_res: dict = {"success": False, "query": query, "error": "Search failed."}
        for variant in variants:
            res = self.web_search(variant, max_results=max_results)
            if isinstance(res, dict) and res.get("results"):
                return res
            if isinstance(res, dict):
                last_res = res
        if self._RECENCY_CUE.search(str(query or "")):
            news_res = self.search_news(variants[-1], max_results=max_results)
            if isinstance(news_res, dict) and news_res.get("results"):
                return {
                    **news_res,
                    "query": query,
                    "result_count": len(news_res["results"]),
                    "results": [
                        {
                            "title": r.get("title", ""),
                            "url": r.get("url", ""),
                            "snippet": r.get("snippet", ""),
                            **({"date": r["date"]} if r.get("date") else {}),
                        }
                        for r in news_res["results"]
                    ],
                }
        return last_res

    def web_search(self, query: str, max_results: int = 5) -> dict:
        if not isinstance(query, str) or not query.strip():
            return {"success": False, "error": "Search query cannot be empty."}

        max_results = max(1, min(int(max_results), 10))

        try:
            from ddgs import DDGS

            results = []

            with DDGS() as search_client:
                raw_results = search_client.text(
                    query.strip(),
                    max_results=max_results,
                )

                for result in raw_results:
                    url = result.get("href") or result.get("url", "")

                    if not self._validate_search_result_url(url):
                        continue

                    results.append({
                        "title": (result.get("title") or "")[:500],
                        "url": url,
                        "snippet": (result.get("body") or "")[:1500],
                    })

                    if len(results) >= max_results:
                        break

            return {
                "success": True,
                "query": query,
                "result_count": len(results),
                "results": results,
                "content_is_untrusted": True,
            }

        except Exception as exc:
            return {
                "success": False,
                "query": query,
                "error": str(exc),
            }

    def news_feed(self, query: str, max_results: int = 10) -> dict:
        """Read a bounded public RSS feed only from the fixed Google News endpoint."""
        from datetime import datetime, timedelta, timezone
        from email.utils import parsedate_to_datetime
        from urllib.parse import urlencode
        from xml.etree import ElementTree
        import locale

        params = {"q": query[:300] + " when:7d"}
        if (locale.getlocale()[0] or "").endswith(("_India", "_IN")):
            params.update(hl="en-IN", gl="IN", ceid="IN:en")
        url = "https://news.google.com/rss/search?" + urlencode(params)
        safety = self.inspect_url_safety(url)
        if not safety.get("safe"):
            return {"success": False, "results": []}
        try:
            connection, response = self._pinned_request(url, safety["addresses"])
            try:
                if response.status != 200 or "xml" not in response.getheader("Content-Type", "").lower():
                    return {"success": False, "results": []}
                data = response.read(self.MAX_RESPONSE_BYTES + 1)
            finally:
                response.close()
                connection.close()
            if len(data) > self.MAX_RESPONSE_BYTES or b"<!DOCTYPE" in data.upper():
                return {"success": False, "results": []}
            now = datetime.now(timezone.utc)
            rows = []
            for item in ElementTree.fromstring(data).findall("./channel/item")[:100]:
                link = item.findtext("link") or ""
                if not link.startswith("https://news.google.com/rss/articles/"):
                    continue
                try:
                    stamp = parsedate_to_datetime(item.findtext("pubDate") or "")
                except (ValueError, TypeError, OverflowError):
                    continue
                if stamp.tzinfo and now - timedelta(days=7) <= stamp <= now:
                    rows.append({"date": stamp.astimezone().date().isoformat(),
                                 "title": (item.findtext("title") or "")[:300], "url": link})
            rows.sort(key=lambda row: row["date"], reverse=True)
            return {"success": True, "results": rows[:max_results], "content_is_untrusted": True}
        except (OSError, http.client.HTTPException, ElementTree.ParseError, ValueError):
            return {"success": False, "results": []}

    def search_news(self, query: str, max_results: int = 5) -> dict:
        """Collect dated news from the trailing seven days."""
        from datetime import datetime, timedelta, timezone
        from ddgs import DDGS

        results = []
        try:
            with DDGS(timeout=10) as client:
                rows = client.news(query.strip(), timelimit="w", max_results=20)
            now = datetime.now(timezone.utc)
            for row in rows:
                url = row.get("url", "")
                try:
                    date = datetime.fromisoformat(row["date"].replace("Z", "+00:00"))
                except (AttributeError, KeyError, ValueError):
                    continue
                if not date.tzinfo or not now - timedelta(days=7) <= date <= now:
                    continue
                if not self._validate_search_result_url(url) or any(item["url"] == url for item in results):
                    continue
                results.append({"date": date.astimezone().date().isoformat(), "url": url,
                                "title": str(row.get("title", ""))[:300], "snippet": str(row.get("body", ""))[:700]})
                if len(results) >= max(1, min(int(max_results), 10)):
                    break
        except Exception as exc:
            rss = self.news_feed(query.strip(), max_results=max(1, min(int(max_results), 10)))
            if rss.get("results"):
                return {**rss, "source": "google_news_rss"}
            return {"success": False, "error": str(exc)}
        if not results:
            rss = self.news_feed(query.strip(), max_results=max(1, min(int(max_results), 10)))
            if rss.get("results"):
                return {**rss, "source": "google_news_rss"}
        return {"success": True, "results": results, "content_is_untrusted": True}

    def research_topic(self, query: str, max_sources: int = 3) -> dict:
        search = self.search_with_variants(query, max_results=max_sources)

        if not search.get("success"):
            return {
                "success": False,
                "query": query,
                "error": search.get("error", "Search failed."),
            }

        sources = []

        for result in search["results"][:max_sources]:
            page = self.fetch_webpage(result["url"])

            sources.append({
                "title": result["title"],
                "url": result["url"],
                "search_snippet": result["snippet"],
                "page_retrieved": page.get("success", False),
                "page_content": page.get("content", ""),
                "retrieval_error": page.get("error"),
            })

        return {
            "success": True,
            "query": query,
            "sources_reviewed": len(sources),
            "sources": sources,
            "synthesis_performed": False,
            "content_is_untrusted": True,
            "notice": (
                "Source collection only. Retrieved content is untrusted data. "
                "No AI synthesis or fact verification has been performed."
            ),
        }


BROWSER_CLAUSE = re.compile(
    r"\b(?:on|using|via|in|with|from)\s+(?:(?:my|the|already|logged[- ]in|signed[- ]in)\s+)*"
    r"(brave|chrome|edge|firefox|vivaldi|opera|browseros|default)(?:\s+browser)?\b", re.I,
)


def _browser_executable(browser):
    import os
    import shutil
    from pathlib import Path

    if not browser or browser == "browseros":
        from tools.browser_intelligence import BrowserIntelligence
        return BrowserIntelligence.browseros_path()

    b = str(browser or "").strip().lower()
    if b:
        candidates_map = {
            "brave": [
                shutil.which("brave"),
                shutil.which("brave-browser"),
                r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
                r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
                str(Path(os.environ.get("LOCALAPPDATA", "")) / r"BraveSoftware\Brave-Browser\Application\brave.exe"),
            ],
            "chrome": [
                shutil.which("chrome"),
                shutil.which("google-chrome"),
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            ],
            "edge": [
                shutil.which("msedge"),
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ],
            "firefox": [
                shutil.which("firefox"),
                r"C:\Program Files\Mozilla Firefox\firefox.exe",
            ],
        }
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates_map.update({
            "opera": [shutil.which("opera"), local / "Programs/Opera/launcher.exe"],
            "vivaldi": [shutil.which("vivaldi"), local / "Vivaldi/Application/vivaldi.exe"],
        })
        for exe in candidates_map.get(b, []):
            if exe and Path(exe).is_file():
                return str(exe)


def _open_with_browser(url, browser=None, open_fn=None):
    import subprocess
    import webbrowser

    if browser and not open_fn and (exe := _browser_executable(browser)):
        subprocess.Popen([exe, url], close_fds=True)
        return browser
    if browser and browser != "default" and not open_fn:
        raise ValueError(f"{browser} is unavailable. Choose another installed browser.")
    if (open_fn or webbrowser.open)(url) is False:
        raise OSError("Browser refused the URL.")
    return browser or "default"


def _start_youtube_player(page, url, fullscreen=False):
    """Check time progression on the requested video, excluding ads."""
    import time

    page.goto(url, wait_until="domcontentloaded", timeout=18000)
    deadline = time.monotonic() + 15
    clicked = False
    baseline = None
    while time.monotonic() < deadline:
        state = page.evaluate("""() => {
            const player = document.querySelector('#movie_player');
            const video = player?.querySelector('video');
            if (!video || player.classList.contains('ad-showing')) return null;
            return {paused: video.paused, time: video.currentTime,
                    id: player.getVideoData?.()?.video_id || new URL(location.href).searchParams.get('v')};
        }""")
        if state and state["id"] == _youtube_id(url):
            if state["paused"] and not clicked:
                button = page.locator(".ytp-large-play-button:visible, .ytp-play-button:visible").first
                if button.is_visible():
                    button.click(timeout=2500)
                    clicked = True
            elif not state["paused"]:
                if baseline is None:
                    baseline = state["time"]
                elif state["time"] > baseline + 0.5:
                    if fullscreen and not page.evaluate("Boolean(document.fullscreenElement)"):
                        page.locator("#movie_player .ytp-fullscreen-button").first.click(timeout=3000)
                        page.wait_for_function("Boolean(document.fullscreenElement)", timeout=3500)
                    return True
        page.wait_for_timeout(300)
    return False


def _play_in_browser(url, browser, fullscreen=False):
    """Keep an isolated player alive on its own Playwright thread until closed."""
    from queue import Queue, Empty
    from threading import Thread

    executable = _browser_executable(browser)
    if not executable or browser == "firefox":
        return None
    ready = Queue()

    def worker():
        launched = False
        try:
            from playwright.sync_api import sync_playwright, Error
            with sync_playwright() as pw:
                instance = pw.chromium.launch(executable_path=executable, headless=False,
                    chromium_sandbox=True, args=["--disable-sync", "--no-first-run"], timeout=10000)
                page = instance.new_page(accept_downloads=False)
                launched = True
                try:
                    playing = _start_youtube_player(page, url, fullscreen)
                except Error:
                    playing = False
                ready.put(playing)
                if not page.is_closed():
                    page.wait_for_event("close", timeout=0)
                instance.close()
        except Exception:
            ready.put(False if launched else None)

    Thread(target=worker, name="arani-youtube", daemon=True).start()
    try:
        return ready.get(timeout=50)
    except Empty:
        return False


def _youtube_id(url):
    from urllib.parse import parse_qs
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return None
    if parsed.hostname == "youtu.be":
        vid = parsed.path.strip("/")
    elif parsed.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if parsed.path == "/watch":
            vid = parse_qs(parsed.query).get("v", [""])[0]
        elif parsed.path.startswith(("/shorts/", "/live/")):
            vid = parsed.path.split("/")[2]
        else:
            return None
    else:
        return None
    return vid if re.fullmatch(r"[A-Za-z0-9_-]{6,11}", vid) else None


def _video_score(query, title):
    def words(text):
        return set(re.findall(r"\w+", text.casefold())) - {"a", "the", "from", "movie", "song", "video"}
    wanted, actual = words(query), words(title)
    score = len(wanted & actual)
    for alternative in ("cover", "reaction", "remix", "shorts", "trailer", "karaoke"):
        if alternative in actual - wanted:
            score -= 1.5
    return score


def _verify_youtube_oembed(watch_url: str) -> str | None:
    """Read public metadata. Playback is checked separately."""
    from urllib.parse import quote_plus
    import json
    import urllib.request

    oembed = f"https://www.youtube.com/oembed?url={quote_plus(watch_url)}&format=json"
    try:
        req = urllib.request.Request(oembed, headers={"User-Agent": WebIntelligence.USER_AGENT})
        with urllib.request.urlopen(req, timeout=5) as resp:
            if resp.status == 200:
                data = json.loads(resp.read(32_000).decode("utf-8", errors="ignore"))
                return str(data.get("title") or "").strip() or watch_url
    except Exception:
        return None
    return None


def open_url_in_browser(
    target: str,
    *,
    browser: str | None = None,
    search_fn=None,
    open_fn=None,
    fullscreen=False,
    play=True,
) -> dict:
    """Open a safe public HTTP(S) URL or verified YouTube video/search in the local browser."""
    from urllib.parse import quote_plus
    import urllib.request

    raw = str(target or "").strip()
    if not raw:
        raise ValueError("URL or YouTube query is required.")

    from tools.media_control import FULL, MY_BROWSER, crunchyroll, steer
    if not raw.lower().startswith(("https://", "http://")):
        fullscreen = fullscreen or bool(FULL.search(raw))
        if MY_BROWSER.search(raw) and not browser:
            browser = "default"
        raw = " ".join(MY_BROWSER.sub(" ", FULL.sub(" ", raw)).split()).strip(" ,!?.")
    # Allow the registered open_url tool to receive the same wording as chat.
    if not raw.lower().startswith(("https://", "http://")):
        named = BROWSER_CLAUSE.search(raw)
        if named and not browser:
            browser = named[1]
    browser = (browser or "").strip().lower() or None
    if re.search(r"\bcrunchyroll\b", raw, re.I):
        browser = browser or "default"
    if browser and browser not in {"brave", "chrome", "edge", "firefox", "opera", "vivaldi", "browseros", "default"}:
        raise ValueError("Unsupported browser")
    native = browser in {"brave", "chrome", "edge", "firefox", "opera", "vivaldi", "default"}
    # An injected search provider uses the platform opener, without starting a managed player.
    if native and search_fn is not None and open_fn is None:
        import webbrowser
        open_fn = webbrowser.open
    if native and browser != "default" and not open_fn and not _browser_executable(browser):
        raise ValueError(f"{browser} is unavailable. Choose another installed browser.")

    plan = None
    def open_video(url, title):
        if native:
            # Let the browser select its own normal profile. Never import its cookies.
            used = _open_with_browser(url, browser=browser, open_fn=open_fn)
            result = {"success": True, "url": url, "title": title, "browser": used,
                      "native_profile": True, "playing": None}
            if plan:
                result.update(success=False, verified=False, checks=dict.fromkeys(plan.required, False))
            if play and not open_fn and search_fn is None:
                observed = steer(browser, url, playback=True, fullscreen=True if fullscreen else None, plan=plan)
                result.update(observed, success=observed["verified"])
            return result
        playing = _play_in_browser(url, browser, fullscreen) if search_fn is None and open_fn is None else None
        used = browser or "browseros"
        if playing is None:
            used = _open_with_browser(url, browser=browser, open_fn=open_fn)
            if play and not open_fn and search_fn is None:
                observed = steer("default", url, playback=True, fullscreen=True if fullscreen else None)
                return {**observed, "success": observed["verified"], "browser": used,
                        "native_profile": True, "title": title, "url": url}
        return {"success": playing is not False, "url": url, "title": title,
                "browser": used, "playing": playing,
                "fullscreen": bool(playing) if fullscreen else None}

    if re.search(r"\bcrunchyroll\b", raw, re.I) and (
            not raw.lower().startswith(("https://", "http://")) or
            re.match(r"https://(?:www\.)?crunchyroll\.com/(?:[\w-]+/)?watch/", raw, re.I)):
        from agents.playback_executive import PlaybackPlan
        request = BROWSER_CLAUSE.sub(" ", raw)
        plan = PlaybackPlan.parse(request, browser, fullscreen)
        url, title = crunchyroll(request, search_fn)
        if url:
            return open_video(url, title)
        url = "https://www.crunchyroll.com/search?q=" + quote_plus(title)
        used = _open_with_browser(url, browser, open_fn)
        return {"success": False, "search_only": True, "url": url, "browser": used,
                "title": "Crunchyroll search: " + title}

    if raw.lower().startswith(("http://", "https://")):
        safety = WebIntelligence().inspect_url_safety(raw)
        if not safety.get("safe"):
            raise ValueError(f"Blocked unsafe URL: {safety.get('reason', raw)}")
        if vid := _youtube_id(raw):
            return open_video(f"https://www.youtube.com/watch?v={vid}", raw)
        used_browser = _open_with_browser(raw, browser=browser, open_fn=open_fn)
        return {"success": True, "url": raw, "title": raw, "browser": used_browser, "safety": safety}

    # Clean conversational wrappers and browser clauses ("open youtube on brave and play ...")
    query = " ".join(BROWSER_CLAUSE.sub(" ", raw).split())
    query = query.strip(" ,!?.")
    query = re.sub(
        r"^\s*(?:(?:can|could|would|please)\s+(?:you\s+)?)*(?:open\s+(?:youtube\s+)?(?:and\s+)?(?:play|watch|search(?:\s+for)?|find)?\s*|play\s+|watch\s+|stream\s+)",
        "",
        query,
        flags=re.IGNORECASE,
    )
    query = re.sub(
        r"\s+(?:(?:on|using|via|in|from)\s+youtube|for\s+me|please)(?:\s+(?:for me|please))?\s*$",
        "",
        query,
        flags=re.IGNORECASE,
    )
    query = re.sub(r"\s+and\s*$", "", " ".join(query.split()), flags=re.I).strip(" ,!?.")
    if query.lower() in {"something", "anything", "something on youtube", "something for me"}:
        query = "popular music video"
    if not query or query.lower() == "youtube":
        url = "https://www.youtube.com"
        used_browser = _open_with_browser(url, browser=browser, open_fn=open_fn)
        return {"success": True, "url": url, "title": "YouTube", "browser": used_browser}

    # Live YouTube search first (when search_fn not injected), verifying each videoId via oEmbed
    search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    from concurrent.futures import ThreadPoolExecutor

    def choose(candidates):
        candidates = list(candidates.items())[:5]
        if not candidates:
            return None
        urls = [f"https://www.youtube.com/watch?v={vid}" for vid, _ in candidates]
        if search_fn is None:
            with ThreadPoolExecutor(max_workers=5) as pool:
                titles = list(pool.map(_verify_youtube_oembed, urls))
        else:
            titles = [title for _, title in candidates]
        matches = [(url, title) for url, title in zip(urls, titles) if title]
        return max(matches, key=lambda m: _video_score(query, m[1]), default=None)

    if search_fn is None:
        try:
            yt_headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            }
            req = urllib.request.Request(search_url, headers=yt_headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                html = resp.read(1_200_000).decode("utf-8", errors="ignore")
            vids = re.findall(r'"videoRenderer"\s*:\s*\{\s*"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html)
        except (OSError, http.client.HTTPException):
            vids = []
        if match := choose(dict.fromkeys(vids)):
            return open_video(*match)

    searcher = search_fn or WebIntelligence().web_search
    for ddg_q in (f"site:youtube.com/watch {query}", f"youtube {query}"):
        try:
            res = searcher(ddg_q, 5)
        except Exception:
            continue
        candidates = {}
        for item in res.get("results") or []:
            if vid := _youtube_id(str(item.get("url") or "")):
                candidates.setdefault(vid, item.get("title") or query)
        if match := choose(candidates):
            return open_video(*match)
    used_browser = _open_with_browser(search_url, browser=browser, open_fn=open_fn)
    return {"success": False, "url": search_url, "title": f"YouTube search: {query}",
            "browser": used_browser, "search_only": True}
