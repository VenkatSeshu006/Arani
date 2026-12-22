"""Unified two-way sync coordinator across all configured Arani connectors.

Reuses real adapters (`notion_sync`, IMAP watcher, `CRMStore`) and reports honestly
when a connector is configured but has no automated background sync adapter yet.
Logs every connector sync outcome/failure to `Telemetry/`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from core.crm.store import CRMStore
from core.env_setup import connector_catalog_status
from Telemetry import record_event


def _sync_email_replies(store: CRMStore, allow_network: bool) -> dict[str, Any]:
    host = os.environ.get("ARANI_IMAP_HOST", "").strip()
    user = os.environ.get("ARANI_IMAP_USER", "").strip()
    password = os.environ.get("ARANI_IMAP_PASSWORD", "").strip()
    if not (host and user and password):
        return {"connector": "email", "status": "skipped", "reason": "IMAP not configured"}
    if not allow_network:
        return {"connector": "email", "status": "skipped", "reason": "network disabled"}

    from integrations.channels.email_watcher import search_imap_messages

    res = search_imap_messages(
        host=host, user=user, password=password,
        allow_network=True, query="UNSEEN", limit=25,
    )
    if not isinstance(res, dict) or not res.get("ok"):
        return {"connector": "email", "status": "failed", "error": str((res or {}).get("error") or "IMAP pull failed")}

    contacts = {
        str(c.get("email") or "").strip().lower(): c
        for c in store.list_contacts(limit=500)
        if str(c.get("email") or "").strip()
    }
    matched = 0
    for msg in res.get("messages") or []:
        sender = str(msg.get("from") or "").lower()
        subj = str(msg.get("subject") or "(no subject)")[:120]
        for addr, contact in contacts.items():
            if addr in sender:
                existing = store.list_activities(contact_id=contact["contact_id"], limit=30)
                if not any(subj in str(a.get("summary") or "") for a in existing):
                    store.log_activity(
                        contact_id=contact["contact_id"],
                        kind="email_reply",
                        direction="inbound",
                        summary=f"Reply from {addr}: {subj}",
                    )
                    matched += 1
                break
    return {"connector": "email", "status": "ok", "pulled": matched, "pushed": 0, "note": "Outbound SMTP stays approval-gated."}


def sync_all_connectors(
    arani_root: str | Path,
    *,
    allow_network: bool = False,
    direction: str = "both",
    notion_database_id: str = "",
) -> dict[str, Any]:
    """Run sync across all connected Arani integrations and record results in Telemetry/."""
    root = Path(arani_root)
    crm_db = root / "data" / "arani_crm.db"
    crm_db.parent.mkdir(parents=True, exist_ok=True)
    store = CRMStore(crm_db)

    results: list[dict[str, Any]] = []

    # 1. Notion <-> Arani CRM (full two-way)
    if os.environ.get("NOTION_API_KEY", "").strip():
        from core.crm.notion_sync import sync_crm_with_notion
        n_res = sync_crm_with_notion(
            store,
            allow_network=allow_network,
            direction=direction,
            database_id=notion_database_id,
        )
        row = {"connector": "notion", "status": "ok" if n_res.get("ok") else "failed", **n_res}
        results.append(row)
        record_event(
            "connector_sync",
            "notion",
            status=row["status"],
            error=str(row.get("error") or ""),
            detail={"pulled": row.get("pulled", 0), "pushed": row.get("pushed", 0)},
            root=root,
        )

    # 2. Email IMAP replies -> CRM (inbound sync; outbound SMTP stays approval-gated)
    e_res = _sync_email_replies(store, allow_network=allow_network)
    if e_res["status"] != "skipped":
        results.append(e_res)
        record_event(
            "connector_sync",
            "email",
            status=e_res["status"],
            error=str(e_res.get("error") or ""),
            detail={"pulled": e_res.get("pulled", 0)},
            root=root,
        )

    # 3. Report other configured connectors honestly (on-demand via MCP/adapter, no fabricated auto-sync)
    handled = {"notion", "email", "imap", "smtp", "gmail"}
    for entry in connector_catalog_status():
        cid = str(entry.get("id") or "").lower()
        if cid in handled or not entry.get("connected"):
            continue
        results.append({
            "connector": cid,
            "status": "configured_on_demand",
            "note": "Connected; automated two-way sync adapter is not yet implemented for this service.",
        })

    ok_count = sum(1 for r in results if r.get("status") == "ok")
    fail_count = sum(1 for r in results if r.get("status") == "failed")
    return {
        "ok": fail_count == 0,
        "synced_count": ok_count,
        "failed_count": fail_count,
        "results": results,
    }
