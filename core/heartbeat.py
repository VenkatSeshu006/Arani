"""Proactive Heartbeat and Daily Brief builder for Arani (zero-LLM deterministic checks)."""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parseaddr
import json
from pathlib import Path
from typing import Any, Callable


class ProactiveHeartbeat:
    """Collects local workspace, trace, and optional watcher signals for proactive alerts & daily briefs."""

    def __init__(
        self,
        arani_root: str | Path,
        *,
        workspace_root: str | Path | None = None,
        email_watcher: Any = None,
        notify_fn: Callable[[str], Any] | None = None,
        deliver_to: dict[str, str] | None = None,
        allow_network: bool = False,
        config: dict[str, Any] | None = None,
    ):
        self.arani_root = Path(arani_root)
        self.workspace_root = Path(workspace_root) if workspace_root else (self.arani_root / "workspace" / "projects")
        self.email_watcher = email_watcher
        self.notify_fn = notify_fn
        self.deliver_to = dict(deliver_to) if deliver_to else None
        self.allow_network = bool(allow_network)
        self.config = config
        self._last_brief = None

    def collect_signals(self) -> dict[str, Any]:
        """Gather recent failed/incomplete runs, pending workspace TODOs, and optional unread emails."""
        failed_runs: list[str] = []
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        trace_file = self.arani_root / "data" / "traces" / f"{today}.jsonl"
        if trace_file.is_file():
            for raw in trace_file.read_text(encoding="utf-8", errors="replace").splitlines()[-50:]:
                try:
                    row = json.loads(raw)
                except Exception:
                    continue
                if row.get("status") in {"failed", "incomplete"}:
                    failed_runs.append(f"{row.get('agent')} ({row.get('status')})")

        pending_todos: list[str] = []
        if self.workspace_root.is_dir():
            for name in ("tasks.md", "leads.md", "study_log.md", "notes.md"):
                p = self.workspace_root / name
                if p.is_file():
                    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                        s = line.strip()
                        if s.startswith("- [ ]"):
                            pending_todos.append(f"{name}: {s[5:].strip()[:80]}")

        unread_emails: list[str] = []
        if self.email_watcher is not None and hasattr(self.email_watcher, "poll_once"):
            try:
                for mail in self.email_watcher.poll_once() or []:
                    subj = str(mail.get("subject", "(no subject)"))[:80]
                    unread_emails.append(subj)
            except Exception:
                pass

        due_crm_followups: list[str] = []
        outreach_replies: list[str] = []
        crm_db = self.arani_root / "data" / "arani_crm.db"
        if crm_db.is_file():
            try:
                from core.crm.store import CRMStore
                crm = CRMStore(crm_db)
                for d in crm.due_followups(limit=5):
                    who = d.get("contact_name") or d.get("contact_id")
                    due_crm_followups.append(f"{d.get('title')} ({who}, due {d.get('next_follow_up_at')})")
                if self.allow_network:
                    import os
                    imap_host = os.environ.get("ARANI_IMAP_HOST", "").strip()
                    imap_user = os.environ.get("ARANI_IMAP_USER", "").strip()
                    imap_pass = os.environ.get("ARANI_IMAP_PASSWORD", "").strip()
                    if imap_host and imap_user and imap_pass:
                        pitched_emails = {
                            str(c.get("email") or "").strip().lower(): c
                            for c in crm.list_contacts(limit=100)
                            if str(c.get("email") or "").strip()
                        }
                        if pitched_emails:
                            from integrations.channels.email_watcher import search_imap_messages
                            mail_res = search_imap_messages(
                                host=imap_host, user=imap_user, password=imap_pass,
                                allow_network=True, query="UNSEEN", limit=20,
                            )
                            for msg in (mail_res.get("messages") or []) if isinstance(mail_res, dict) else []:
                                _, sender = parseaddr(str(msg.get("from") or ""))
                                addr = sender.casefold()
                                contact = pitched_emails.get(addr)
                                if contact:
                                    outreach_replies.append(
                                        f"{contact.get('name') or addr}: {str(msg.get('subject') or '(no subject)')[:80]}"
                                    )
            except Exception:
                pass

        scheduler_db = self.arani_root / "data" / "arani_scheduler.db"
        if scheduler_db.is_file():
            import sqlite3
            from contextlib import closing
            try:
                with closing(sqlite3.connect(scheduler_db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                    rows = db.execute("SELECT data FROM scheduler_executions ORDER BY rowid DESC LIMIT 50")
                    for row, in rows:
                        run = json.loads(row)
                        if not str(run.get("started_at", "")).startswith(today):
                            continue
                        if run.get("delivery_error") or run.get("status") == "failed":
                            issue = "delivery failed" if run.get("delivery_error") else "execution failed"
                            failed_runs.append(f"Scheduled task {str(run.get('job_id'))[:8]} ({issue})")
            except (sqlite3.Error, ValueError):
                failed_runs.append("Schedule history unavailable")

        admin_attention: list[str] = []
        admin_db = self.arani_root / "data" / "arani_admin.db"
        if admin_db.is_file():
            try:
                from core.admin_tracker import AdminTracker
                admin_attention = AdminTracker(admin_db).morning_brief_lines(limit=8)
            except Exception:
                pass

        return {
            "failed_runs": failed_runs[-5:],
            "pending_todos": pending_todos[:10],
            "unread_emails": unread_emails[:5],
            "due_crm_followups": due_crm_followups,
            "outreach_replies": outreach_replies[:10],
            "admin_attention": admin_attention,
        }

    def build_daily_brief(self, signals: dict[str, Any] | None = None) -> str:
        sig = signals if signals is not None else self.collect_signals()
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        lines = [f"Arani Daily Brief ({date_str})"]
        if sig["failed_runs"]:
            lines.append("Alerts (recent failed/incomplete runs):")
            lines.extend(f"- {item}" for item in sig["failed_runs"])
        if sig["unread_emails"]:
            lines.append("Unread Emails:")
            lines.extend(f"- {subj}" for subj in sig["unread_emails"])
        if sig["pending_todos"]:
            lines.append("Pending Workspace Items:")
            lines.extend(f"- {todo}" for todo in sig["pending_todos"])
        if sig.get("outreach_replies"):
            lines.append("Outreach Replies Detected:")
            lines.extend(f"- {item}" for item in sig["outreach_replies"])
        if sig.get("due_crm_followups"):
            lines.append("Due CRM Follow-ups:")
            lines.extend(f"- {item}" for item in sig["due_crm_followups"])
        if sig.get("admin_attention"):
            lines.append("Everyday Admin & Goals:")
            lines.extend(f"- {item}" for item in sig["admin_attention"])
        if len(lines) == 1:
            lines.append("- All clear: no pending items or recent failures.")
        return "\n".join(lines)

    def consolidate_memory_if_due(self, min_interval_minutes: int = 60) -> dict[str, Any] | None:
        """Promote durable memories into curated MEMORY.md sections once the DB goes quiet."""
        from memory.terminal import enabled
        if not enabled(self.config or {}):
            return None
        mem_dir = self.arani_root / "memory"
        db_path = mem_dir / "arani_memory.db"
        if not db_path.is_file():
            return None
        dreams_path = mem_dir / "DREAMS.md"
        if dreams_path.is_file():
            stamp = dreams_path.stat().st_mtime
            wal = db_path.with_name(db_path.name + "-wal")
            if max(db_path.stat().st_mtime, wal.stat().st_mtime if wal.exists() else 0) <= stamp:
                return None
            age_sec = datetime.now(timezone.utc).timestamp() - stamp
            if age_sec < min_interval_minutes * 60:
                return None
        try:
            from memory.manager import MemoryManager

            return MemoryManager(db_path=db_path).consolidate_dreams()
        except Exception:
            return None

    def tick(self, *, force: bool = False) -> str | None:
        """Check signals and call notify_fn only if actionable (or force=True)."""
        self.consolidate_memory_if_due()
        quiet = ((self.config or {}).get("briefing") or {}).get("quiet_hours")
        if quiet and not force:
            try:
                start, stop = (datetime.strptime(value.strip(), "%H:%M").time() for value in str(quiet).split("-"))
            except ValueError:
                import logging
                logging.getLogger(__name__).warning("Invalid briefing.quiet_hours, expected HH:MM-HH:MM")
                return None
            current = datetime.now().time()
            if (start <= current < stop if start <= stop else current >= start or current < stop):
                return None
        sig = self.collect_signals()
        has_actionable = bool(
            sig["failed_runs"] or sig["pending_todos"] or sig["unread_emails"]
            or sig.get("due_crm_followups") or sig.get("outreach_replies") or sig.get("admin_attention")
        )
        if not has_actionable and not force:
            self._last_brief = None
            return None
        brief = self.build_daily_brief(sig)
        if not force and brief == self._last_brief:
            return None
        try:
            from Telemetry import record_event as _tel_record
            _tel_record(
                "heartbeat",
                "tick",
                status="ok",
                detail={"actionable": has_actionable, "failed_runs": len(sig.get("failed_runs") or []), "outreach_replies": len(sig.get("outreach_replies") or [])},
                root=self.arani_root,
            )
        except Exception:
            pass
        if self.notify_fn is not None:
            self.notify_fn(brief)
        if self.deliver_to and self.deliver_to.get("channel") and self.deliver_to.get("chat_id"):
            from integrations.channels.daemon import deliver_cron_result

            receipt = deliver_cron_result(
                self.deliver_to["channel"],
                str(self.deliver_to["chat_id"]),
                brief,
                allow_network=self.allow_network,
                config=self.config,
            )
            if getattr(receipt, "delivered", None) is False:
                return brief
        self._last_brief = brief
        return brief
