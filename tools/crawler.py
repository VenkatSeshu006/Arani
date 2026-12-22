"""Small same-origin crawl batches. Only WebIntelligence downloads static HTML."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
from urllib.parse import urldefrag, urljoin, urlsplit

from memory.knowledge import KnowledgeStore
from tools.web_intelligence import WebIntelligence


def _url(raw):
    url = urldefrag(raw.strip()).url
    parts = urlsplit(url)
    if (parts.scheme not in {"http", "https"} or not parts.hostname or "@" in parts.netloc
            or parts.port not in (None, 80, 443) or len(url) > 2048 or "\\" in url
            or any(c.isspace() for c in url)):
        raise ValueError("Expected a public HTTP(S) URL without credentials.")
    return parts._replace(path=parts.path or "/").geturl()


def knowledge(root, config):
    model = config.get("model", {})
    return KnowledgeStore(Path(root) / "data/arani_knowledge.db",
                          config.get("workspace", {}).get("root") or Path(root) / "workspace/projects",
                          embedding_model=model.get("embedding_model"),
                          model_url=model.get("base_url", "http://127.0.0.1:64733/v1"))


def _robots_parser(seed: str, web: WebIntelligence):
    """Best-effort robots.txt parser for the target origin (fails open if unavailable)."""
    from urllib.robotparser import RobotFileParser
    parts = urlsplit(seed)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    rp = RobotFileParser()
    try:
        resp = web.fetch_webpage(robots_url, full_text=True, crawl=True)
        raw = str(resp.get("content") or "") if resp.get("success") else ""
        if any(k in raw.lower() for k in ("user-agent:", "disallow:", "allow:")):
            rp.parse(raw.splitlines())
            return rp
    except Exception:
        pass
    return None


def _sitemap_urls(seed: str, web: WebIntelligence, limit: int = 20) -> list[str]:
    """Best-effort same-origin URL discovery from /sitemap.xml."""
    import re as _re
    parts = urlsplit(seed)
    sm_url = f"{parts.scheme}://{parts.netloc}/sitemap.xml"
    try:
        resp = web.fetch_webpage(sm_url, full_text=True, crawl=True)
        raw = str(resp.get("content") or "") if resp.get("success") else ""
        if "<urlset" not in raw.lower() and "<loc>" not in raw.lower():
            return []
        found = []
        for m in _re.findall(r"<loc>\s*(https?://[^<\s]+)\s*</loc>", raw, _re.I):
            try:
                norm = _url(m)
            except ValueError:
                continue
            if urlsplit(norm)[:2] == parts[:2] and not urlsplit(norm).query:
                found.append(norm)
                if len(found) >= limit:
                    break
        return found
    except Exception:
        return []


def scrapy_available() -> bool:
    """Return True when the optional Scrapy package is installed."""
    from importlib.util import find_spec
    return find_spec("scrapy") is not None


def crawl(root, config, url, *, limit=5, refresh=False, dynamic=False, web=None, engine="builtin"):
    if engine == "scrapy" and not scrapy_available():
        raise RuntimeError("Scrapy is not installed; install scrapy to use the optional Scrapy backend.")
    if engine == "scrapy":
        raise NotImplementedError("Scrapy is optional and has no registered crawl adapter.")
    if engine != "builtin":
        raise ValueError("engine must be 'builtin' or 'scrapy'.")
    security = config.get("security", {})
    if not all(security.get(k) is True for k in ("allow_network", "web_research_enabled")):
        raise PermissionError("Web research is disabled.")
    crawler_cfg = config.get("crawler", {})
    if crawler_cfg.get("enabled") is False:
        raise PermissionError("Crawler is disabled in Arani configuration.")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("Use a batch size between 1 and 20.")
    seed = _url(url)
    web = web or WebIntelligence()
    robots = _robots_parser(seed, web) if crawler_cfg.get("respect_robots_txt", True) else None
    max_pages = max(1, min(50, int(crawler_cfg.get("max_pages", 50))))
    max_depth = max(0, min(10, int(crawler_cfg.get("max_depth", 2))))
    sitemap = _sitemap_urls(seed, web) if max_depth and max_pages > 1 else []
    store = knowledge(root, config)
    counts = dict(indexed=0, unchanged=0, duplicates=0, skipped=0, failed=0)
    changed_urls: list[str] = []
    errors = []
    db = Path(root) / "data/arani_crawl.db"
    with closing(sqlite3.connect(db, timeout=2)) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS pages(
            seed TEXT, url TEXT, state TEXT DEFAULT 'pending', digest TEXT,
            PRIMARY KEY(seed,url))""")
        if "depth" not in {row[1] for row in conn.execute("PRAGMA table_info(pages)")}:
            conn.execute("ALTER TABLE pages ADD COLUMN depth INTEGER DEFAULT 1")
            conn.execute("UPDATE pages SET depth=0 WHERE seed=url")
        with conn:
            conn.execute("INSERT OR IGNORE INTO pages(seed,url) VALUES (?,?)", (seed, seed))
            conn.execute("UPDATE pages SET depth=0 WHERE seed=? AND url=?", (seed, seed))
            total = conn.execute("SELECT count(*) FROM pages WHERE seed=?", (seed,)).fetchone()[0]
            for sm_link in sitemap:
                if total >= max_pages:
                    break
                total += conn.execute("INSERT OR IGNORE INTO pages(seed,url) VALUES (?,?)", (seed, sm_link)).rowcount
            if refresh and not conn.execute(
                "SELECT 1 FROM pages WHERE seed=? AND state='pending'", (seed,)
            ).fetchone():
                conn.execute("UPDATE pages SET state='pending' WHERE seed=?", (seed,))
        for _ in range(limit):
            # A crash rolls back only this page. Keep the queue separate from the knowledge DB.
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT url,depth FROM pages WHERE seed=? AND state='pending' ORDER BY rowid LIMIT 1",
                                   (seed,)).fetchone()
                if not row:
                    break
                target, depth = row
                if depth > max_depth or (robots is not None and not robots.can_fetch("Arani", target)):
                    counts["skipped"] += 1
                    conn.execute("UPDATE pages SET state='skipped' WHERE seed=? AND url=?", (seed, target))
                    continue
                try:
                    page = web.fetch_webpage(target, full_text=True, crawl=True)
                    if not page.get("success"):
                        raise ValueError(page.get("error", "Download failed"))
                    if page.get("control"):
                        raise ValueError("Control documents cannot be indexed.")
                    links = page.get("links", [])
                    if dynamic or (crawler_cfg.get("browser_fallback") and not page.get("content", "").strip()):
                        from tools.browser_intelligence import BrowserIntelligence
                        page = BrowserIntelligence(web).render_webpage(target)
                        links = [*links, *page.get("links", [])]
                    if not page.get("success") or urlsplit(page["url"])[:2] != urlsplit(seed)[:2]:
                        raise ValueError("Rendering failed or left the original site.")
                    body = page["content"].strip()
                    if not body:
                        raise ValueError("Empty page. Try a dynamic crawl.")
                    digest = sha256(" ".join(body.split()).encode()).hexdigest()
                    match = conn.execute("SELECT url FROM pages WHERE seed=? AND digest=? AND state='done'",
                                         (seed, digest)).fetchone()
                    if match:
                        counts["duplicates"] += 1
                        if target != match[0]:
                            store.delete_document(store._document_id(target))
                        state = "duplicate"
                    else:
                        prior_digest = conn.execute("SELECT digest FROM pages WHERE seed=? AND url=?", (seed, target)).fetchone()
                        meta = page.get("metadata")
                        doc = store.index_web(target, page.get("title"), body, meta if isinstance(meta, dict) else {})
                        counts["unchanged" if doc.get("unchanged") else "indexed"] += 1
                        if prior_digest and prior_digest[0] and prior_digest[0] != digest:
                            changed_urls.append(target)
                        state = "done"
                    conn.execute("UPDATE pages SET state=?, digest=? WHERE seed=? AND url=?",
                                 (state, digest, seed, target))
                    total = conn.execute("SELECT count(*) FROM pages WHERE seed=?", (seed,)).fetchone()[0]
                    for href in links:
                        if total >= max_pages or depth >= max_depth:
                            break
                        try:
                            link = _url(urljoin(page["url"], href))
                        except ValueError:
                            continue
                        if urlsplit(link)[:2] == urlsplit(seed)[:2] and not urlsplit(link).query:
                            total += conn.execute("INSERT OR IGNORE INTO pages(seed,url,depth) VALUES (?,?,?)",
                                                  (seed, link, depth + 1)).rowcount
                except Exception as exc:
                    errors.append(f"{target}: {str(exc)[:160]}")
                    counts["failed"] += 1
                    conn.execute("UPDATE pages SET state='failed' WHERE seed=? AND url=?", (seed, target))
        pending = conn.execute("SELECT count(*) FROM pages WHERE seed=? AND state='pending'", (seed,)).fetchone()[0]
    return {**counts, "pending": pending, "changed_urls": changed_urls, "errors": errors, "content_is_untrusted": True}


def terminal_request(text, root, config):
    search = re.fullmatch(r"(?:search (?:my )?knowledge(?: for)?|/knowledge) (.+)", text, re.I)
    match = re.fullmatch(r"(?:please )?(/?crawl|refresh|ingest) (dynamic )?(https?://\S+)"
                         r"(?: (?:up to )?(\d+) pages?)?(?: (daily|weekly))?", text, re.I)
    if not search and not match:
        return None
    try:
        if search:
            hits = knowledge(root, config).search(search[1], limit=5)
            answer = "\n\n".join(f"{hit['path']}\n{hit['text'][:450]}" for hit in hits)
            return dict(intent="QUESTION", status="completed", answer=answer or "No matches.",
                        source_label="Local knowledge", content_is_untrusted=True)
        action, render, url, count, schedule = match.groups()
        options = dict(url=_url(url), dynamic=bool(render), limit=int(count or (1 if action.lower() == "ingest" else 5)))
        result = crawl(root, config, refresh=action.lower() == "refresh", **options)
        answer = ("Indexed {indexed}, unchanged {unchanged}, duplicate {duplicates}, skipped {skipped}, failed {failed}, queued {pending}."
                  .format(**result))
        if result["errors"]:
            answer += "\n" + result["errors"][0]
        elif schedule:
            from core.scheduler.models import ScheduledJob
            from core.scheduler.store import SchedulerStore
            seconds = 86400 if schedule.lower() == "daily" else 604800
            first = (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
            jobs = SchedulerStore(Path(root) / "data/arani_scheduler.db")
            job_id = "crawl-" + sha256(f"{options['url']}:{options['dynamic']}:{seconds}".encode()).hexdigest()[:24]
            if existing := jobs.get_job(job_id):
                return dict(intent="QUESTION", status="completed", result=result, source_label="Crawler",
                            answer=answer + f"\nExisting {schedule} job {existing.job_id} ({existing.status}).")
            job = ScheduledJob(name="Update web knowledge", job_id=job_id, task=options["url"], schedule_type="interval",
                               interval_seconds=seconds, run_at=first, next_run=first,
                               metadata={"execution_mode": "mechanical", "mechanical_kind": "crawl",
                                         "crawl": options})
            answer += f"\nScheduled {schedule} job {jobs.save_job(job)}."
        return dict(intent="QUESTION", status="incomplete" if result["failed"] else "completed",
                    answer=answer, source_label="Crawler", result=result, content_is_untrusted=True)
    except Exception as exc:
        return dict(intent="QUESTION", status="failed", answer=f"Crawler: {str(exc)[:200]}")
