"""Two-way Notion <-> Arani CRM synchronization using stdlib urllib (zero extra deps)."""

from __future__ import annotations

import json
import os
from typing import Any
import urllib.request

from core.crm.store import CRMStore

_DEAL_STAGES = {"lead", "qualified", "proposal", "negotiation", "won", "lost"}

NOTION_VERSION = "2022-06-28"
NOTION_TAG_PREFIX = "notion:"


def _notion_request(method: str, path: str, token: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"https://api.notion.com/v1{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        },
        method=method,
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _plain_text(items: Any) -> str:
    if not isinstance(items, list):
        return ""
    return "".join(str(x.get("plain_text") or "") for x in items if isinstance(x, dict)).strip()


def _prop_value(prop: dict[str, Any]) -> Any:
    ptype = prop.get("type")
    if ptype == "title":
        return _plain_text(prop.get("title"))
    if ptype == "rich_text":
        return _plain_text(prop.get("rich_text"))
    if ptype == "email":
        return str(prop.get("email") or "").strip()
    if ptype == "phone_number":
        return str(prop.get("phone_number") or "").strip()
    if ptype == "url":
        return str(prop.get("url") or "").strip()
    if ptype == "number":
        return prop.get("number")
    if ptype in {"select", "status"}:
        obj = prop.get(ptype) or {}
        return str(obj.get("name") or "").strip()
    return ""


def _pick(props: dict[str, dict[str, Any]], names: tuple[str, ...]) -> Any:
    lowered = {k.lower(): v for k, v in props.items()}
    for n in names:
        if n in lowered:
            val = _prop_value(lowered[n])
            if val not in ("", None):
                return val
    return ""


def discover_leads_database(token: str, explicit_db_id: str = "") -> str:
    """Return configured NOTION_LEADS_DATABASE_ID or auto-discover a leads/CRM database."""
    db_id = str(explicit_db_id or os.environ.get("NOTION_LEADS_DATABASE_ID", "")).strip()
    if db_id:
        return db_id
    res = _notion_request(
        "POST",
        "/search",
        token,
        {"filter": {"property": "object", "value": "database"}, "page_size": 25},
    )
    results = [r for r in (res.get("results") or []) if isinstance(r, dict)]
    for hint in ("lead", "crm", "exampleco", "client", "pipeline"):
        for r in results:
            title = _plain_text(r.get("title")).lower()
            if hint in title and r.get("id"):
                return str(r["id"])
    if results and results[0].get("id"):
        return str(results[0]["id"])
    raise ValueError("No Notion database found. Share a Leads/CRM database with your Notion integration.")


def _normalize_stage(raw_stage: str) -> str:
    s = str(raw_stage or "").strip().lower().replace(" ", "_")
    if s in _DEAL_STAGES:
        return s
    if any(k in s for k in ("won", "closed", "done", "converted")):
        return "won"
    if any(k in s for k in ("lost", "dead", "reject", "archived")):
        return "lost"
    if any(k in s for k in ("negotiat", "review")):
        return "negotiation"
    if any(k in s for k in ("proposal", "pitched", "sent", "quote")):
        return "proposal"
    if any(k in s for k in ("qualif", "warm", "active")):
        return "qualified"
    return "lead"


def _find_title_and_props(schema: dict[str, Any]) -> tuple[str, dict[str, str]]:
    props = schema.get("properties") or {}
    title_prop = ""
    by_lower: dict[str, str] = {}
    for key, spec in props.items():
        if isinstance(spec, dict):
            by_lower[key.lower()] = key
            if spec.get("type") == "title" and not title_prop:
                title_prop = key
    return title_prop or "Name", by_lower


def _build_notion_props(
    schema: dict[str, Any],
    contact: dict[str, Any],
    deal: dict[str, Any] | None,
) -> dict[str, Any]:
    title_key, by_lower = _find_title_and_props(schema)
    schema_props = schema.get("properties") or {}
    out: dict[str, Any] = {
        title_key: {"title": [{"text": {"content": str(contact.get("name") or "Lead")[:200]}}]},
    }

    def _set_if(names: tuple[str, ...], builder):
        for n in names:
            actual = by_lower.get(n)
            if actual and isinstance(schema_props.get(actual), dict):
                ptype = schema_props[actual].get("type")
                built = builder(ptype)
                if built is not None:
                    out[actual] = built
                return

    company = str(contact.get("company") or "")
    email = str(contact.get("email") or "")
    phone = str(contact.get("phone") or "")
    notes = str(contact.get("notes") or "")
    stage = str((deal or {}).get("stage") or "lead")
    value = float((deal or {}).get("value") or 0)

    if company:
        _set_if(("company", "organization", "business"), lambda t: {"rich_text": [{"text": {"content": company[:200]}}]} if t == "rich_text" else None)
    if email:
        _set_if(("email", "e-mail", "contact email"), lambda t: {"email": email} if t == "email" else ({"rich_text": [{"text": {"content": email}}]} if t == "rich_text" else None))
    if phone:
        _set_if(("phone", "mobile", "whatsapp"), lambda t: {"phone_number": phone} if t == "phone_number" else ({"rich_text": [{"text": {"content": phone}}]} if t == "rich_text" else None))
    if notes:
        _set_if(("notes", "signal", "details"), lambda t: {"rich_text": [{"text": {"content": notes[:400]}}]} if t == "rich_text" else None)
    _set_if(("stage", "status"), lambda t: {"select": {"name": stage}} if t == "select" else ({"status": {"name": stage}} if t == "status" else None))
    if value > 0:
        _set_if(("value", "amount", "deal value", "price", "budget"), lambda t: {"number": value} if t == "number" else None)
    return out


def pull_notion_to_crm(store: CRMStore, token: str, database_id: str) -> int:
    """Upsert rows from Notion Leads database into local CRMStore."""
    res = _notion_request("POST", f"/databases/{database_id}/query", token, {"page_size": 100})
    existing_by_page: dict[str, dict[str, Any]] = {}
    for c in store.list_contacts(limit=500):
        for tag in c.get("tags") or []:
            if isinstance(tag, str) and tag.startswith(NOTION_TAG_PREFIX):
                existing_by_page[tag[len(NOTION_TAG_PREFIX):]] = c
    pulled = 0
    for row in res.get("results") or []:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        page_id = str(row["id"])
        props = row.get("properties") or {}
        name = str(_pick(props, ("name", "title", "lead", "business", "client")) or "").strip()
        if not name:
            continue
        company = str(_pick(props, ("company", "organization", "business")) or name).strip()
        email = str(_pick(props, ("email", "e-mail", "contact email")) or "").strip()
        phone = str(_pick(props, ("phone", "mobile", "whatsapp")) or "").strip()
        notes = str(_pick(props, ("notes", "signal", "details")) or "").strip()
        stage = _normalize_stage(str(_pick(props, ("stage", "status")) or "lead"))
        raw_val = _pick(props, ("value", "amount", "deal value", "price", "budget"))
        try:
            value = float(raw_val) if raw_val not in ("", None) else 0.0
        except (TypeError, ValueError):
            value = 0.0

        tag = f"{NOTION_TAG_PREFIX}{page_id}"
        existing = existing_by_page.get(page_id)
        tags = list(dict.fromkeys([*(existing.get("tags") or [] if existing else []), tag, "notion-sync"]))
        contact = store.upsert_contact(
            name=name,
            company=company,
            email=email,
            phone=phone,
            notes=notes,
            tags=tags,
            contact_id=existing["contact_id"] if existing else None,
        )
        deals = [d for d in store.list_deals(limit=500) if d.get("contact_id") == contact["contact_id"]]
        deal_title = deals[0]["title"] if deals else f"{name} — Notion Lead"
        store.upsert_deal(
            title=deal_title,
            contact_id=contact["contact_id"],
            stage=stage,
            value=value,
            currency="INR",
            deal_id=deals[0]["deal_id"] if deals else None,
        )
        pulled += 1
    return pulled


def push_crm_to_notion(store: CRMStore, token: str, database_id: str) -> int:
    """Push local CRM contacts/deals to the Notion Leads database (create or update)."""
    schema = _notion_request("GET", f"/databases/{database_id}", token)
    deals_by_contact: dict[str, dict[str, Any]] = {}
    for d in store.list_deals(limit=500):
        deals_by_contact.setdefault(str(d.get("contact_id") or ""), d)
    pushed = 0
    for contact in store.list_contacts(limit=500):
        page_id = ""
        for tag in contact.get("tags") or []:
            if isinstance(tag, str) and tag.startswith(NOTION_TAG_PREFIX):
                page_id = tag[len(NOTION_TAG_PREFIX):]
                break
        props = _build_notion_props(schema, contact, deals_by_contact.get(contact["contact_id"]))
        if page_id:
            _notion_request("PATCH", f"/pages/{page_id}", token, {"properties": props})
        else:
            created = _notion_request(
                "POST",
                "/pages",
                token,
                {"parent": {"database_id": database_id}, "properties": props},
            )
            new_pid = str(created.get("id") or "")
            if new_pid:
                tags = list(dict.fromkeys([*(contact.get("tags") or []), f"{NOTION_TAG_PREFIX}{new_pid}", "notion-sync"]))
                store.upsert_contact(
                    name=contact["name"],
                    company=contact.get("company", ""),
                    email=contact.get("email", ""),
                    phone=contact.get("phone", ""),
                    notes=contact.get("notes", ""),
                    tags=tags,
                    contact_id=contact["contact_id"],
                )
        pushed += 1
    return pushed


def sync_crm_with_notion(
    store: CRMStore,
    *,
    allow_network: bool,
    direction: str = "both",
    database_id: str = "",
) -> dict[str, Any]:
    """Run pull, push, or two-way sync between Arani CRM and Notion Leads DB."""
    if not allow_network:
        return {"ok": False, "error": "Network access is disabled (security.allow_network: false)."}
    token = os.environ.get("NOTION_API_KEY", "").strip()
    if not token:
        return {"ok": False, "error": "NOTION_API_KEY is not configured. Run `/connect notion` first."}
    try:
        db_id = discover_leads_database(token, explicit_db_id=database_id)
        mode = (direction or "both").strip().lower()
        pulled = pull_notion_to_crm(store, token, db_id) if mode in {"both", "pull"} else 0
        pushed = push_crm_to_notion(store, token, db_id) if mode in {"both", "push"} else 0
        return {"ok": True, "database_id": db_id, "pulled": pulled, "pushed": pushed, "currency": "INR"}
    except Exception as exc:
        return {"ok": False, "error": f"Notion CRM sync failed: {exc}"}
