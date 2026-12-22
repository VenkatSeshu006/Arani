"""CRM tool wrappers for Arani agents (`tools/crm_tools.py`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.crm.store import CRMStore


class CRMTools:
    """Agent-facing wrappers around CRMStore (data/arani_crm.db)."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        root = Path(__file__).resolve().parents[1]
        self.store = CRMStore(db_path or (root / "data" / "arani_crm.db"))

    def crm_upsert_contact(
        self,
        name: str,
        email: str | None = None,
        phone: str | None = None,
        company: str | None = None,
        channel: str | None = None,
        handle: str | None = None,
        tags: list[str] | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        return self.store.upsert_contact(
            name=name,
            email=email,
            phone=phone,
            company=company,
            channel=channel,
            handle=handle,
            tags=tags,
            notes=notes,
        )

    def crm_create_or_move_deal(
        self,
        title: str,
        contact_id: str,
        stage: str = "lead",
        value: float = 0.0,
        next_follow_up_at: str | None = None,
        deal_id: str | None = None,
    ) -> dict[str, Any]:
        return self.store.upsert_deal(
            title=title,
            contact_id=contact_id,
            deal_id=deal_id,
            stage=stage,
            value=value,
            next_follow_up_at=next_follow_up_at,
        )

    def crm_log_activity(
        self,
        contact_id: str,
        summary: str,
        kind: str = "note",
        direction: str = "outbound",
        deal_id: str = "",
    ) -> dict[str, Any]:
        return self.store.log_activity(
            contact_id=contact_id,
            summary=summary,
            kind=kind,
            direction=direction,
            deal_id=deal_id,
        )

    def crm_search(self, query: str, limit: int = 10) -> dict[str, Any]:
        hits = self.store.search(query=query, limit=limit)
        return {"count": len(hits), "results": hits}

    def crm_pipeline_summary(self, stage: str | None = None) -> dict[str, Any]:
        summary = self.store.pipeline_summary()
        if stage:
            summary["deals"] = self.store.list_deals(stage=stage)
        return summary
