# Arani capability review, 21 December 2026

Reviewed the working tree at 8554079, including uncommitted changes. The primary interface is the terminal.

## What changed

- The router now checks the type of request before selecting desktop controls. Window focus reaches advanced desktop automation. General questions about volume, quality, resumes and next steps stay out of the media route.
- Local generation retains both small Qwen models across router and conversation turns. Larger models still trigger eviction. Logging now records a failed completion only after recovery fails. Seven older failure records showed unloaded models, but they cannot establish whether the original requests ultimately failed.
- The uv pytest launcher uses the running virtual environment for temporary projects. Missing pytest stops code repair and produces an environment diagnostic.
- The personal Markdown profile now excludes project records and automatically replaceable preferences, including during consolidation. Forgetting a saved personal entry by ID removes its matching profile bullet. Ambiguous database matches require a specific ID. Existing private notes were not edited or backfilled.
- OAuth ignores unrelated browser requests and invalid state callbacks while waiting for the real callback. Only the loopback listener was exercised, with a simulated token exchange.

## Crawling and search

Use these terminal requests with a public site that permits crawling.

    crawl https://example.org/ 5 pages
    crawl dynamic https://example.org/ 2 pages
    refresh https://example.org/
    crawl https://example.org/ 5 pages weekly
    search knowledge example

The scheduler worker must be running for recurring updates. A batch resumes pending work first. Refresh starts the next pass when the pending queue is empty. The current configuration limits expansion to 25 pages and two levels. The crawler admits plain text and XML at the two control paths only. It preserves robots line breaks and sitemap markup. Robots retrieval remains best effort. The current implementation does not guarantee compliance with every site-specific rate limit or redirect policy.

DDGS discovers sources. The controlled HTTP fetcher downloads static pages. BeautifulSoup collects links and provides fallback text. Trafilatura extracts article text and metadata. BrowserOS or Chromium renders dynamic content through Playwright. Scout retains the social-profile route. SQLite tracks crawl state and content digests. KnowledgeStore indexes extracted text with the source URL.

### Browser comparison

The local fixture benchmark in tests/acceptance/crawler_bench.py measured one static and one JavaScript page per backend, with three facts and two noise markers on each. Each backend ran in a fresh Python process with a one-second rendering wait. Memory is sampled process-tree RSS and can double count shared pages. Cold imports and launches affect timings. These measurements do not predict general web performance.

| Backend | Facts retained | Noise retained | Static seconds | Dynamic seconds | Peak MiB |
|---|---:|---:|---:|---:|---:|
| BrowserClaw via Playwright and Trafilatura | 6/6 | 0/4 | 4.32 | 2.05 | 636 |
| Chromium via Playwright and Trafilatura | 6/6 | 0/4 | 1.96 | 1.52 | 332 |
| Crawl4AI default Markdown | 6/6 | 4/4 | 3.19 | 1.69 | 386 |

Keep the existing browser stack. Crawl4AI was tested outside the runtime. The small SQLite queue persists URL state and deduplicates bodies across resumed batches. [Scrapy jobs](https://docs.scrapy.org/en/latest/topics/jobs.html) also persist scheduled requests, visited requests and spider state. Revisit a separate adapter when workloads demand larger jobs and custom spider logic. Selecting an unavailable adapter now gives a clear error. Firecrawl remains deferred.

## Validation boundaries

The isolated regression run used a fresh offline uv environment from the lockfile. It passed 1,381 tests with 8 skipped and 11 host-desktop tests deselected. Later edits were checked separately. No live OAuth account, Telegram or Groq authentication was used. No user desktop actions were performed for qualification.

## Live coding and final checks

The subsequent targeted suite passed 196 tests. Its count overlaps the isolated run. The five coding cases below were run locally in temporary workspaces. The first two initially failed because the subprocess interpreter lacked pytest. Both original drafts passed when replayed with the corrected runner. The reported times for those two cases come from fresh runs after that change. The remaining cases passed on their first run.

| Case | Outcome | Seconds |
|---|---|---:|
| Fibonacci | Passed on rerun | 148.81 |
| Binary search | Passed on rerun | 58.41 |
| Refactoring | Passed | 56.20 |
| REST API design | Passed | 107.63 |
| Documentation | Passed | 69.87 |

Overlapping benchmark processes and tests make these timings unsuitable for an isolated speed comparison. The router and chat models returned the correct digit on four alternating local requests in 14.45, 0.15, 0.07 and 0.12 seconds. This confirms recovery and reuse under a short workload. A prolonged mixed workload still needs qualification.
