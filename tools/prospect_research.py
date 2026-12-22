"""Evidence-ranked prospect inspection and CSV/Markdown outreach pack builder."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Callable

PROSPECT_CSV_HEADERS = [
    "Priority",
    "Business",
    "Area",
    "Website",
    "Public contact",
    "Signal observed",
    "Pitch angle",
    "First hook",
    "Status",
    "Next step",
    "Source",
]

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s-]?)?(?:\d[\s-]?){8,12}\d")


def inspect_prospect_site(
    url: str,
    *,
    fetch_fn: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect a prospect URL for concrete website/enquiry signals without fabricating claims."""
    clean_url = str(url or "").strip()
    if not clean_url or not clean_url.startswith(("http://", "https://")):
        return {
            "url": clean_url or "No website found",
            "priority": "A",
            "signals": ["No website found"],
            "public_contact": "",
            "pitch_angle": "First proper website plus AI enquiry assistant",
        }

    signals: list[str] = []
    contacts: list[str] = []
    priority = "B"

    if clean_url.startswith("http://"):
        signals.append("HTTP-only URL (not HTTPS)")
        priority = "A"

    content = ""
    if fetch_fn is not None:
        try:
            fetched = fetch_fn(clean_url)
            content = str(
                fetched.get("content")
                or fetched.get("text")
                or fetched.get("summary")
                or ""
            ).strip()
            if not fetched.get("success", True) or len(content) < 80:
                signals.append("Site loaded blank or very thin in fetch check; verify in browser before claiming broken")
                priority = "A"
        except Exception as exc:
            signals.append(f"Fetch check failed ({type(exc).__name__}); verify manually")

    if content:
        for em in _EMAIL_RE.findall(content)[:2]:
            if em not in contacts:
                contacts.append(em)
        for ph in _PHONE_RE.findall(content)[:2]:
            cleaned_ph = " ".join(ph.split())
            if len(re.sub(r"\D", "", cleaned_ph)) >= 10 and cleaned_ph not in contacts:
                contacts.append(cleaned_ph)

        low = content.lower()
        if not any(tok in low for tok in ("chat", "assistant", "whatsapp", "book", "enquiry", "inquiry")):
            signals.append("No obvious enquiry/chat/booking widget in fetched text")
        if re.search(r"\b202[3-5]\b", content) and "2026" not in content and "2027" not in content:
            signals.append("References older year copy; refresh opportunity")
            priority = "A"
        if len(content) > 1500 and priority != "A" and any(tok in low for tok in ("testimonials", "about", "services")):
            priority = "C"
            signals.append("Polished website; pitch targeted pilot add-on rather than rebuild")

    if not signals:
        signals.append("Basic site presence; verify enquiry flow manually")

    pitch_angle = (
        "Website + AI enquiry assistant bundle"
        if priority == "A"
        else ("AI enquiry assistant add-on" if priority == "B" else "Targeted AI pilot / triage add-on")
    )
    return {
        "url": clean_url,
        "priority": priority,
        "signals": signals,
        "public_contact": "; ".join(contacts),
        "pitch_angle": pitch_angle,
    }


def _render_playbook(
    *,
    offer_title: str,
    portfolio_url: str,
    sender_name: str,
    prospects: list[dict[str, Any]],
) -> str:
    today = datetime.now(timezone.utc).strftime("%d %B %Y")
    who = sender_name or "Arani User"
    port = portfolio_url or "(add your portfolio URL)"
    top_names = ", ".join(p.get("business", "") for p in prospects[:5] if p.get("business")) or "your top A-priority targets"
    return "\n".join([
        f"# Freelance Client Playbook: {offer_title}",
        "",
        f"Prepared for {who}, {today}.",
        f"Portfolio: {port}",
        "",
        "## Positioning",
        f"Lead offer: {offer_title}. Focus on measurable business outcomes (faster enquiry capture, qualified leads, reduced repetitive manual work) rather than generic tool lists.",
        "",
        "Do not claim:",
        "- Guaranteed business outcomes you cannot substantiate.",
        "- Unverified client names, metrics, or confidential employer work.",
        "",
        "Confirm your employment contract permits outside freelance work before outreach, and keep all client work separate from employer time and devices.",
        "",
        "## Offers to test",
        "1. **Focused Pilot (5–7 days):** Small scoped demo/prototype using the prospect's real FAQs or workflow; credit pilot fee toward the full build.",
        "2. **Core Build:** Mobile-first website/workflow + lead capture + analytics.",
        "3. **Full Bundle + Monthly Care:** Core build + AI assistant + 30-day fixes + monthly maintenance.",
        "",
        "## Outreach rules",
        "- Personalize every first message with one concrete observed signal from `prospect-list.csv`.",
        "- Contact businesses through public business channels only; never bulk-spam.",
        "- Always confirm with the user before sending any email, WhatsApp, or DM.",
        "",
        "## Priority targets",
        f"Start with: {top_names}.",
        "",
        "## First-touch message (WhatsApp / Email)",
        f"Hi [Name/Team], I noticed [specific signal]. I build {offer_title} (portfolio: {port}). May I share a short 2-minute demo tailored to [Business Name]?",
        "",
        "## Follow-ups & 14-day plan",
        "- **Day 1–3:** Verify Priority A sites manually, send personalized first messages in small batches.",
        "- **Day 4–7:** Follow up once with a concrete demo offer; update `Status` and `Next step` in `prospect-list.csv`.",
        "- **Day 8–14:** Run discovery calls, propose paid 5–7 day pilots, and log every reply in CRM.",
    ]) + "\n"


def build_prospect_pack(
    workspace_root: str | Path,
    *,
    offer_title: str,
    portfolio_url: str = "",
    sender_name: str = "",
    prospects: list[dict[str, Any]] | None = None,
    query: str = "",
    search_fn: Callable[[str, int], dict[str, Any]] | None = None,
    fetch_fn: Callable[[str], dict[str, Any]] | None = None,
    sync_crm: bool = True,
    crm_db_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build `prospect-list.csv` and `outreach-playbook.md` in workspace_root and optionally sync A/B leads to CRM."""
    root = Path(workspace_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, Any]] = list(prospects or [])
    if not rows and query and search_fn is not None:
        raw = search_fn(query, 8) or {}
        for hit in (raw.get("results") or [])[:8]:
            url = str(hit.get("url") or "").strip()
            title = str(hit.get("title") or url or "Prospect").split(" - ")[0].split(" | ")[0].strip()[:80]
            inspected = inspect_prospect_site(url, fetch_fn=fetch_fn)
            sig = "; ".join(inspected["signals"])
            snippet = str(hit.get("snippet") or "").strip()
            if snippet:
                sig = f"{sig}; {snippet[:120]}"
            rows.append({
                "priority": inspected["priority"],
                "business": title,
                "area": "",
                "website": inspected["url"],
                "public_contact": inspected["public_contact"],
                "signal": sig,
                "pitch_angle": inspected["pitch_angle"],
                "first_hook": f"I noticed {inspected['signals'][0].lower()} for {title}. Would a quick 2-minute demo help?",
                "status": "Not contacted",
                "next_step": "Verify site then send personalized outreach (with approval)",
                "source": url,
            })

    rank_order = {"A": 0, "B": 1, "C": 2}
    rows.sort(key=lambda r: rank_order.get(str(r.get("priority") or "B").upper(), 1))

    csv_path = root / "prospect-list.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(PROSPECT_CSV_HEADERS)
        for r in rows:
            writer.writerow([
                str(r.get("priority") or "B").upper(),
                str(r.get("business") or ""),
                str(r.get("area") or ""),
                str(r.get("website") or ""),
                str(r.get("public_contact") or ""),
                str(r.get("signal") or r.get("signal_observed") or ""),
                str(r.get("pitch_angle") or ""),
                str(r.get("first_hook") or ""),
                str(r.get("status") or "Not contacted"),
                str(r.get("next_step") or ""),
                str(r.get("source") or r.get("website") or ""),
            ])

    playbook_path = root / "outreach-playbook.md"
    playbook_path.write_text(
        _render_playbook(
            offer_title=offer_title or "Freelance Services",
            portfolio_url=portfolio_url,
            sender_name=sender_name,
            prospects=rows,
        ),
        encoding="utf-8",
    )

    crm_synced = 0
    if sync_crm and rows:
        try:
            from core.crm.store import CRMStore
            db = Path(crm_db_path) if crm_db_path else (root / "arani_crm.db")
            store = CRMStore(db)
            for r in rows:
                if str(r.get("priority") or "B").upper() in {"A", "B"} and r.get("business"):
                    contact = store.upsert_contact(
                        name=str(r["business"]),
                        company=str(r["business"]),
                        notes=f"Priority {r.get('priority')}: {r.get('signal', '')}",
                        tags=[f"priority-{str(r.get('priority') or 'B').lower()}", "prospect"],
                    )
                    store.upsert_deal(
                        title=f"{r['business']} — {r.get('pitch_angle') or offer_title}",
                        contact_id=contact["contact_id"],
                        stage="lead",
                    )
                    crm_synced += 1
        except Exception:
            crm_synced = 0

    return {
        "ok": True,
        "csv_path": str(csv_path),
        "playbook_path": str(playbook_path),
        "prospect_count": len(rows),
        "crm_synced": crm_synced,
        "highlights": [
            f"{r.get('priority', 'B')}: {r.get('business', '')} — {r.get('signal', '')[:120]}"
            for r in rows[:5]
        ],
        "note": "No outreach was sent. Confirm contract/policy rules and approve messages before contacting anyone.",
    }


def build_lead_pitch_kit(
    *,
    workspace_root: Path,
    lead_name: str,
    offer_title: str,
    website_url: str = "",
    observed_gap: str = "",
    sender_name: str = "",
    contact_email: str = "",
    crm_db_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a per-lead discovery brief, 3-slide talking-points outline, and draft outreach (never sends)."""
    clean_lead = str(lead_name or "").strip()
    if not clean_lead:
        raise ValueError("lead_name is required.")
    slug = re.sub(r"[^a-z0-9]+", "-", clean_lead.lower()).strip("-") or "lead"
    kits_dir = Path(workspace_root).resolve() / "pitch-kits"
    kits_dir.mkdir(parents=True, exist_ok=True)
    out_path = kits_dir / f"{slug}-pitch-kit.md"
    gap_line = str(observed_gap or "").strip() or "Opportunity to modernize digital presence, lead capture, or workflow automation."
    who = str(sender_name or "").strip() or "Your Name"
    site_line = f"- Website: {website_url}" if website_url else "- Website: (not provided)"
    email_line = f"- Public email: {contact_email}" if contact_email else "- Public email: (confirm before sending)"
    content = (
        f"# Pitch Kit — {clean_lead}\n\n"
        f"> Draft for human review. No external message has been sent.\n\n"
        f"## 1. Account Snapshot\n"
        f"- Lead: {clean_lead}\n"
        f"- Recommended offer: {offer_title}\n"
        f"{site_line}\n"
        f"{email_line}\n"
        f"- Observed gap: {gap_line}\n\n"
        f"## 2. 3-Slide Discovery Deck Outline\n"
        f"1. **What we noticed**: {gap_line}\n"
        f"2. **Proposed solution ({offer_title})**: concrete quick win scoped in 1–2 weeks with measurable conversion/time outcomes.\n"
        f"3. **Low-risk pilot & next step**: fixed-scope starter deliverable, clear milestones, and 10-minute walkthrough.\n\n"
        f"## 3. Talking Points & Objection Handling\n"
        f"- **\"We already have someone\"**: offer a small complementary pilot (e.g., enquiry automation or speed audit) without replacing existing vendors.\n"
        f"- **\"No budget right now\"**: propose a narrow phase-1 fix tied directly to lead capture.\n"
        f"- **\"Send info first\"**: share this 1-page outline and offer a 10-minute slot.\n\n"
        f"## 4. Draft Email (Unsent — Requires Approval)\n"
        f"- Subject: Quick idea for {clean_lead} — {offer_title}\n\n"
        f"Hi {clean_lead} team,\n\n"
        f"I took a look at your presence and noticed: {gap_line}\n"
        f"I help teams implement {offer_title} with a focused, low-risk pilot. "
        f"Would you be open to a quick 10-minute walkthrough this week?\n\n"
        f"Best,\n{who}\n\n"
        f"## 5. Draft WhatsApp Message (Unsent — Manual Send Only)\n"
        f"Hi {clean_lead} team — noticed {gap_line} Happy to share a quick 2-minute idea for {offer_title} if helpful.\n"
    )
    out_path.write_text(content, encoding="utf-8")

    crm_logged = False
    if crm_db_path is not None and Path(crm_db_path).is_file():
        try:
            from core.crm.store import CRMStore
            store = CRMStore(crm_db_path)
            contact = store.upsert_contact(
                name=clean_lead,
                company=clean_lead,
                email=contact_email,
                notes=f"Pitch kit drafted: {out_path.name}",
                tags=["pitch-kit-ready"],
            )
            store.log_activity(
                activity_type="note",
                summary=f"Drafted pitch kit for {clean_lead} ({offer_title}): {out_path.name}",
                contact_id=contact["contact_id"],
                channel="internal",
            )
            crm_logged = True
        except Exception:
            crm_logged = False

    return {
        "ok": True,
        "lead": clean_lead,
        "pitch_kit_path": str(out_path),
        "crm_logged": crm_logged,
        "sent": False,
    }
