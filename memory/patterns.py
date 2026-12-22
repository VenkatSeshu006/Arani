"""SQLite + FTS5 + vector RAG pattern library backed by `KnowledgeStore` (`collection='patterns'`)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from memory.knowledge import KnowledgeStore

PATTERNS_COLLECTION = "patterns"

DEFAULT_PATTERNS: list[dict[str, str]] = [
    {
        "key": "clients-scoping",
        "title": "Freelance Client Scoping Pattern",
        "body": (
            "When asked to find freelance clients or leads without a niche/location: "
            "first explain concretely what Arani can do end-to-end (research real prospects, build a ranked "
            "prospect-list.csv and outreach-playbook.md, sync Priority A/B leads to CRM, draft personalized outreach, "
            "and ask approval before contacting anyone). Then ask 3-5 sharp scoping questions (service/skills, "
            "ideal client/location, portfolio/resume, budget/hours) and invite even a rough answer to start."
        ),
    },
    {
        "key": "portfolio-resume-synthesis",
        "title": "Resume & Portfolio Synthesis Pattern",
        "body": (
            "When the user pastes a resume, shares a portfolio URL, or corrects an earlier assumption: "
            "explicitly acknowledge the correction, update working notes, synthesize their real strengths into "
            "a clear positioning statement, tiered service packages (Pilot / Core Build / Bundle + Care Plan), "
            "realistic client routes, concrete portfolio fixes, and practical constraints (employer contract, hours, pricing)."
        ),
    },
    {
        "key": "prospect-outreach-playbook",
        "title": "Prospect Research & Outreach Playbook Pattern",
        "body": (
            "Inspect actual target websites via fetch_webpage/render_webpage/prospect_build_pack for concrete signals "
            "(missing site, blank page to verify in browser, HTTP-only, outdated copy, typos, hiring/new branch, "
            "missing enquiry/booking flow). Rank Priority A/B/C, save prospect-list.csv and outreach-playbook.md, "
            "sync Priority A/B to CRM, and explicitly confirm no outreach was sent without approval."
        ),
    },
    {
        "key": "integration-onboarding",
        "title": "Connector & Integration Onboarding Pattern",
        "body": (
            "Use integration_guide and CONNECTOR_CATALOG to return the official connect portal URL, exact env keys, "
            "/connect <service> command, or Plugins -> Connectors UI path for Gmail/IMAP/SMTP, Notion, Google Workspace, "
            "Zomato, Swiggy, Meta, GitHub, Canva, Dropbox, Zoom, Shopify, Stripe, Eight Sleep, Withings, OpenTable, Uber, "
            "and Zapier MCP. For unknown services, search the web for official API/MCP setup docs."
        ),
    },
    {
        "key": "everyday-admin-brief",
        "title": "Everyday Admin, Watchlist & Morning Brief Pattern",
        "body": (
            "Persist bills, renewals, deliveries, appointments, bookings, deadlines, watchlists, goals, and checklists "
            "via admin_track so they surface in Muse Dash and ProactiveHeartbeat morning briefs. Always disclose the "
            "exact polling interval (never claim continuous real-time detection) and ask before paying or cancelling."
        ),
    },
    {
        "key": "travel-shopping-comparison",
        "title": "Travel, Food, Events & Shopping Pattern",
        "body": (
            "Verify live prices, hours, flight status, and cancellation/refund terms with cited URLs. Compare total "
            "delivered cost (taxes, fees, baggage, shipping) in a table. Prepare baskets/itineraries/reservations, "
            "track bookings/watches via admin_track, and pause for explicit approval before spending money."
        ),
    },
    {
        "key": "decision-finance-analysis",
        "title": "Decision Comparison & Personal Finance Pattern",
        "body": (
            "Run all totals, interest, affordability, and payoff calculations via calculate or Python—never guess math. "
            "List every assumption explicitly, present a Criteria x Options table with strongest trade-offs/counter-arguments, "
            "cite live rates/rules with URLs, and note regulated financial/legal/medical boundaries."
        ),
    },
    {
        "key": "health-goals-boundary",
        "title": "Health, Fitness & Personal Goals Pattern",
        "body": (
            "Ground metrics only in user-provided exports or messages. Track goals/milestones locally via admin_track(kind='goal'), "
            "respect dietary/injury/time constraints, organize clinician questions clearly, and state plainly that Arani "
            "is not a substitute for qualified medical advice."
        ),
    },
]


def open_pattern_store(arani_root: str | Path, config: dict[str, Any] | None = None) -> KnowledgeStore:
    root = Path(arani_root)
    cfg = config or {}
    model_cfg = cfg.get("model") or {}
    return KnowledgeStore(
        db_path=root / "data" / "arani_knowledge.db",
        workspace_root=root / "workspace" / "projects",
        embedding_model=str(model_cfg.get("embedding_model") or "").strip(),
        model_url=str(model_cfg.get("base_url") or "http://127.0.0.1:64733/v1").strip(),
    )


def save_pattern(store: KnowledgeStore, key: str, title: str, body: str) -> dict[str, Any]:
    clean_key = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(key or "").strip().lower()).strip("-_")
    if not clean_key:
        raise ValueError("Pattern key is required.")
    clean_title = " ".join(str(title or clean_key).split())
    clean_body = str(body or "").strip()
    if not clean_body:
        raise ValueError("Pattern body is required.")
    text = f"# {clean_title}\n\n{clean_body}"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    path = f"patterns/{clean_key}.md"
    return store._index_text(
        path, text, digest, len(text.encode("utf-8")), 0, False, collection=PATTERNS_COLLECTION
    )


def seed_default_patterns(store: KnowledgeStore) -> int:
    """Idempotently seed missing default patterns without overwriting user-edited entries."""
    existing = {
        doc.get("path", "")
        for doc in store.list_documents(limit=200, collection=PATTERNS_COLLECTION)
    }
    added = 0
    for item in DEFAULT_PATTERNS:
        path = f"patterns/{item['key']}.md"
        if path in existing:
            continue
        save_pattern(store, item["key"], item["title"], item["body"])
        added += 1
    return added


def retrieve_patterns(
    arani_root: str | Path,
    config: dict[str, Any] | None,
    query: str,
    *,
    limit: int = 2,
) -> str:
    """Retrieve the top matching RAG patterns from `collection='patterns'`."""
    clean_q = str(query or "").strip()
    if not clean_q:
        return ""
    try:
        store = open_pattern_store(arani_root, config)
        seed_default_patterns(store)
        mode = "hybrid" if store.embedding_model else "keyword"
        hits = store.search(clean_q, limit=limit, collection=PATTERNS_COLLECTION, mode=mode)
    except Exception:
        return ""
    if not hits:
        return ""
    lines = ["Retrieved RAG patterns (guidance from local SQLite knowledge store):"]
    for hit in hits[:limit]:
        snippet = str(hit.get("snippet") or hit.get("text") or "").strip().replace("\n", " ")[:420]
        if snippet:
            lines.append(f"- [{hit.get('path', 'pattern')}] {snippet}")
    return "\n".join(lines) if len(lines) > 1 else ""
