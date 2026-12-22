"""Run each backend in a fresh process against the same synthetic pages."""
import asyncio
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys
import threading
import time

import psutil


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        article = ("<article><h1>Atlas bulletin</h1><p>The Atlas observatory measured 317 meteors "
                   "on Friday. Researchers verified each observation against a second camera. "
                   "The final report is due in October.</p></article>")
        if self.path == "/dynamic":
            article = f"<script>setTimeout(()=>document.body.insertAdjacentHTML('beforeend','{article}'),100)</script>"
        html = f"<html><body><nav>MenuMarker</nav>{article}<footer>FooterMarker</footer></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(html.encode())

    def log_message(self, *args):
        pass


async def run(name, url):
    start = time.perf_counter()
    if name == "crawl4ai":
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CacheMode
        async with AsyncWebCrawler(config=BrowserConfig(headless=True, verbose=False)) as crawler:
            result = await crawler.arun(url=url, config=CrawlerRunConfig(
                cache_mode=CacheMode.BYPASS, delay_before_return_html=1, verbose=False))
            assert result.success, result.error_message
            text = str(result.markdown)
    else:
        from playwright.async_api import async_playwright
        from trafilatura import extract
        exe = Path(os.environ["LOCALAPPDATA"]) / "BrowserClaw/Application/chrome.exe"
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(executable_path=str(exe) if name == "browseros" else None,
                                                chromium_sandbox=True)
            page = await browser.new_page()
            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_timeout(1000)
            text = extract(await page.content()) or await page.locator("body").inner_text()
            await browser.close()
    facts = sum(s in text for s in ("317", "Friday", "October"))
    noise = sum(s in text for s in ("MenuMarker", "FooterMarker"))
    print(name, url.split("/")[-1], facts, noise, round(time.perf_counter()-start, 2), flush=True)


if __name__ == "__main__":
    samples = []
    proc = psutil.Process()

    def sample():
        while True:
            try:
                samples.append(sum(p.memory_info().rss for p in [proc, *proc.children(recursive=True)]))
            except psutil.Error:
                pass
            time.sleep(.05)

    server = HTTPServer(("127.0.0.1", 0), Fixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=sample, daemon=True).start()
    for route in ("static", "dynamic"):
        asyncio.run(run(sys.argv[1], f"http://127.0.0.1:{server.server_port}/{route}"))
    print("Peak sampled tree MiB", round(max(samples)/2**20))
