"""
Pluggable external channel adapters (Telegram, WhatsApp) for Arani Gateway v0.2.0.

All outbound network sends are fail-closed unless `allow_network=True` and a valid
environment token is configured. Inbound webhook normalization works safely offline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hmac
import json
import logging
import os
from pathlib import Path
import secrets
import threading
import time
from typing import Any, Callable

logger = logging.getLogger(__name__)


@dataclass
class InboundMessage:
    channel: str
    sender_id: str
    chat_id: str
    text: str
    raw: dict[str, Any] = field(default_factory=dict)
    received_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    is_group: bool = False
    mentioned: bool = False


@dataclass
class OutboundMessage:
    channel: str
    chat_id: str
    text: str
    delivered: bool = False
    error: str | None = None


class BaseChannelAdapter:
    name: str = "base"

    def __init__(self, *, allow_network: bool = False, transport: Callable[..., dict] | None = None):
        self.allow_network = bool(allow_network)
        self.transport = transport

    def parse_webhook(self, payload: dict[str, Any]) -> InboundMessage:
        raise NotImplementedError

    def send_message(self, chat_id: str, text: str) -> OutboundMessage:
        raise NotImplementedError


class TelegramChannelAdapter(BaseChannelAdapter):
    """Telegram Bot API adapter (Bot token read strictly from ARANI_TELEGRAM_BOT_TOKEN)."""

    name = "telegram"

    def parse_webhook(self, payload: dict[str, Any]) -> InboundMessage:
        msg = payload.get("message") or payload.get("edited_message") or {}
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        text = str(msg.get("text") or payload.get("text") or "").strip()
        is_group = str(chat.get("type") or "").lower() in {"group", "supergroup"}
        entities = msg.get("entities") or []
        has_mention = any(
            isinstance(e, dict) and e.get("type") in {"mention", "bot_command"}
            for e in entities
        )
        mentioned = bool(payload.get("mentioned") or has_mention or text.startswith("/"))
        return InboundMessage(
            channel=self.name,
            sender_id=str(sender.get("id", payload.get("sender_id", "unknown"))),
            chat_id=str(chat.get("id", payload.get("chat_id", "unknown"))),
            text=text,
            raw=dict(payload),
            is_group=is_group,
            mentioned=mentioned,
        )

    def send_message(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(
                channel=self.name,
                chat_id=chat_id,
                text=text,
                delivered=False,
                error="Outbound Telegram send blocked (security.allow_network=false).",
            )
        token = os.environ.get("ARANI_TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            return OutboundMessage(
                channel=self.name,
                chat_id=chat_id,
                text=text,
                delivered=False,
                error="ARANI_TELEGRAM_BOT_TOKEN is not configured.",
            )
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        body = {"chat_id": chat_id, "text": text[:4096]}
        return self._post_telegram(url, chat_id, text, body)

    def send_approval_prompt(self, owner_id: int | str, text: str, approval_id: str) -> OutboundMessage:
        """Send an approval prompt with Telegram inline keyboard buttons strictly to the owner ID."""
        chat_id = str(owner_id).strip()
        if not chat_id:
            return OutboundMessage(self.name, "", text, False, "Owner ID is required for Telegram approval prompts.")
        token = os.environ.get("ARANI_TELEGRAM_BOT_TOKEN", "").strip()
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound Telegram send blocked (security.allow_network=false).")
        if not token:
            return OutboundMessage(self.name, chat_id, text, False, "ARANI_TELEGRAM_BOT_TOKEN is not configured.")
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        body = {
            "chat_id": chat_id,
            "text": text[:4096],
            "reply_markup": {
                "inline_keyboard": [[
                    {"text": "Approve", "callback_data": f"approve:{approval_id}"},
                    {"text": "Deny", "callback_data": f"deny:{approval_id}"},
                ]]
            },
        }
        return self._post_telegram(url, chat_id, text, body)

    def _post_telegram(self, url: str, chat_id: str, text: str, body: dict[str, Any]) -> OutboundMessage:
        if self.transport is not None:
            self.transport("POST", url, body)
            return OutboundMessage(channel=self.name, chat_id=chat_id, text=text, delivered=True)
        import requests
        resp = requests.post(url, json=body, timeout=15)
        return OutboundMessage(
            channel=self.name,
            chat_id=chat_id,
            text=text,
            delivered=resp.status_code < 400,
            error=None if resp.status_code < 400 else f"HTTP {resp.status_code}",
        )


class WhatsAppChannelAdapter(BaseChannelAdapter):
    """WhatsApp Cloud API / webhook adapter (token from ARANI_WHATSAPP_TOKEN)."""

    name = "whatsapp"

    def parse_webhook(self, payload: dict[str, Any]) -> InboundMessage:
        # Support both Meta Cloud API nested webhook format and clean flat bridge payloads
        entries = payload.get("entry") or []
        if entries and isinstance(entries, list):
            changes = (entries[0].get("changes") or [{}])[0]
            value = changes.get("value") or {}
            messages = value.get("messages") or []
            if messages:
                msg = messages[0]
                text_obj = msg.get("text") or {}
                sender = str(msg.get("from", "unknown"))
                return InboundMessage(
                    channel=self.name,
                    sender_id=sender,
                    chat_id=sender,
                    text=str(text_obj.get("body", "")).strip(),
                    raw=dict(payload),
                )
        sender = str(payload.get("from", payload.get("sender_id", "unknown")))
        chat_id = str(payload.get("chat_id", sender))
        return InboundMessage(
            channel=self.name,
            sender_id=sender,
            chat_id=chat_id,
            text=str(payload.get("text", "")).strip(),
            raw=dict(payload),
            is_group=bool(payload.get("isGroup") or payload.get("is_group") or "@g.us" in chat_id),
            mentioned=bool(payload.get("mentioned")),
        )

    def send_message(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(
                channel=self.name,
                chat_id=chat_id,
                text=text,
                delivered=False,
                error="Outbound WhatsApp send blocked (security.allow_network=false).",
            )
        token = os.environ.get("ARANI_WHATSAPP_TOKEN", "").strip()
        phone_id = os.environ.get("ARANI_WHATSAPP_PHONE_ID", "").strip()
        bridge_url = os.environ.get("ARANI_WHATSAPP_BRIDGE_URL", "").strip().rstrip("/")
        if bridge_url and (not token or not phone_id):
            url = f"{bridge_url}/send"
            body = {"to": chat_id, "text": text[:4096]}
            if self.transport is not None:
                self.transport("POST", url, body)
                return OutboundMessage(channel=self.name, chat_id=chat_id, text=text, delivered=True)
            import requests
            resp = requests.post(url, json=body, timeout=15)
            return OutboundMessage(
                channel=self.name,
                chat_id=chat_id,
                text=text,
                delivered=resp.status_code < 400,
                error=None if resp.status_code < 400 else f"HTTP {resp.status_code}",
            )
        if not token or not phone_id:
            return OutboundMessage(
                channel=self.name,
                chat_id=chat_id,
                text=text,
                delivered=False,
                error="ARANI_WHATSAPP_TOKEN/ARANI_WHATSAPP_PHONE_ID or ARANI_WHATSAPP_BRIDGE_URL is not configured.",
            )
        url = f"https://graph.facebook.com/v19.0/{phone_id}/messages"
        body = {
            "messaging_product": "whatsapp",
            "to": chat_id,
            "type": "text",
            "text": {"body": text[:4096]},
        }
        if self.transport is not None:
            self.transport("POST", url, body)
            return OutboundMessage(channel=self.name, chat_id=chat_id, text=text, delivered=True)
        import requests
        resp = requests.post(
            url,
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        return OutboundMessage(
            channel=self.name,
            chat_id=chat_id,
            text=text,
            delivered=resp.status_code < 400,
            error=None if resp.status_code < 400 else f"HTTP {resp.status_code}",
        )


class DiscordChannelAdapter(BaseChannelAdapter):
    name = "discord"

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage:
        author = payload.get("author") or {}
        return InboundMessage(
            channel=self.name,
            user_id=str(author.get("id", "unknown")),
            chat_id=str(payload.get("channel_id", "")),
            text=str(payload.get("content", "")).strip(),
            metadata={"message_id": payload.get("id")},
        )

    def send_text(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound Discord send blocked (security.allow_network=false).")
        token = os.environ.get("ARANI_DISCORD_BOT_TOKEN", "").strip()
        if not token:
            return OutboundMessage(self.name, chat_id, text, False, "ARANI_DISCORD_BOT_TOKEN is not configured.")
        url = f"https://discord.com/api/v10/channels/{chat_id}/messages"
        body = {"content": text[:2000]}
        if self.transport is not None:
            self.transport("POST", url, body)
            return OutboundMessage(self.name, chat_id, text, True)
        import requests
        resp = requests.post(url, json=body, headers={"Authorization": f"Bot {token}"}, timeout=15)
        return OutboundMessage(self.name, chat_id, text, resp.status_code < 400, None if resp.status_code < 400 else f"HTTP {resp.status_code}")


class SlackChannelAdapter(BaseChannelAdapter):
    name = "slack"

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage:
        ev = payload.get("event") or payload
        return InboundMessage(
            channel=self.name,
            user_id=str(ev.get("user", "unknown")),
            chat_id=str(ev.get("channel", "")),
            text=str(ev.get("text", "")).strip(),
            metadata={"ts": ev.get("ts")},
        )

    def send_text(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound Slack send blocked (security.allow_network=false).")
        token = os.environ.get("ARANI_SLACK_BOT_TOKEN", "").strip()
        if not token:
            return OutboundMessage(self.name, chat_id, text, False, "ARANI_SLACK_BOT_TOKEN is not configured.")
        url = "https://slack.com/api/chat.postMessage"
        body = {"channel": chat_id, "text": text[:4000]}
        if self.transport is not None:
            self.transport("POST", url, body)
            return OutboundMessage(self.name, chat_id, text, True)
        import requests
        resp = requests.post(url, json=body, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        return OutboundMessage(self.name, chat_id, text, resp.status_code < 400, None if resp.status_code < 400 else f"HTTP {resp.status_code}")


def _clean_header_value(value: str, field: str) -> str:
    """Reject CR/LF header injection in email headers."""
    text = str(value or "").strip()
    if "\r" in text or "\n" in text:
        raise ValueError(f"Invalid {field}: newline characters are not allowed.")
    return text


def send_smtp_email(
    to: str | list[str],
    subject: str,
    body: str,
    *,
    allow_network: bool = False,
    html_body: str = "",
    cc: str | list[str] | None = None,
    bcc: str | list[str] | None = None,
    reply_to: str = "",
    attachments: list[str] | None = None,
    workspace_root: Path | None = None,
    transport: Callable[[str, str, dict[str, Any]], Any] | None = None,
) -> dict[str, Any]:
    """Send an email over SMTP using ARANI_SMTP_* env vars (fail-closed when allow_network=False)."""
    if not allow_network and transport is None:
        return {"ok": False, "error": "Outbound Email send blocked (security.allow_network=false)."}

    smtp_host = os.environ.get("ARANI_SMTP_HOST", "").strip()
    if not smtp_host:
        return {"ok": False, "error": "ARANI_SMTP_HOST is not configured. Run `/connect smtp` first."}

    raw_port = os.environ.get("ARANI_SMTP_PORT", "587").strip() or "587"
    try:
        smtp_port = int(raw_port)
        if not (1 <= smtp_port <= 65535):
            raise ValueError
    except ValueError:
        return {"ok": False, "error": f"Invalid ARANI_SMTP_PORT: {raw_port!r}"}

    smtp_user = os.environ.get("ARANI_SMTP_USER", "").strip()
    smtp_pass = os.environ.get("ARANI_SMTP_PASSWORD", "").strip()
    sender = _clean_header_value(os.environ.get("ARANI_SMTP_FROM", "").strip() or smtp_user or "arani@localhost", "From")

    def _norm_addrs(val: str | list[str] | None) -> list[str]:
        if not val:
            return []
        items = [val] if isinstance(val, str) else list(val)
        out: list[str] = []
        for item in items:
            for part in str(item).split(","):
                addr = _clean_header_value(part, "recipient")
                if addr:
                    if "@" not in addr:
                        raise ValueError(f"Invalid email address: {addr!r}")
                    out.append(addr)
        return out

    to_list = _norm_addrs(to)
    if not to_list:
        return {"ok": False, "error": "At least one recipient email address (`to`) is required."}
    cc_list = _norm_addrs(cc)
    bcc_list = _norm_addrs(bcc)
    clean_subject = _clean_header_value(subject or "(no subject)", "Subject")

    if transport is not None:
        transport("SMTP", smtp_host, {
            "from": sender,
            "to": to_list,
            "cc": cc_list,
            "bcc": bcc_list,
            "subject": clean_subject,
            "text": body,
            "port": smtp_port,
        })
        return {"ok": True, "to": to_list, "subject": clean_subject, "host": smtp_host, "port": smtp_port}

    from email.message import EmailMessage
    import mimetypes
    import smtplib
    import ssl

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    if bcc_list:
        msg["Bcc"] = ", ".join(bcc_list)
    if reply_to:
        msg["Reply-To"] = _clean_header_value(reply_to, "Reply-To")
    msg["Subject"] = clean_subject
    msg.set_content(body or "")
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    if attachments:
        root = workspace_root.resolve() if workspace_root else None
        for rel in attachments:
            p = (root / rel).resolve() if root else Path(rel).resolve()
            if root is not None:
                try:
                    p.relative_to(root)
                except ValueError:
                    return {"ok": False, "error": f"Attachment outside workspace: {rel}"}
            if not p.is_file():
                return {"ok": False, "error": f"Attachment not found: {rel}"}
            ctype, _ = mimetypes.guess_type(str(p))
            maintype, subtype = (ctype.split("/", 1) if ctype and "/" in ctype else ("application", "octet-stream"))
            msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)

    ssl_ctx = ssl.create_default_context()
    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20, context=ssl_ctx) as server:
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
                server.ehlo()
                server.starttls(context=ssl_ctx)
                server.ehlo()
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
    except Exception as exc:
        return {"ok": False, "error": f"SMTP send failed: {exc}"}

    return {"ok": True, "to": to_list, "subject": clean_subject, "host": smtp_host, "port": smtp_port}


class EmailChannelAdapter(BaseChannelAdapter):
    name = "email"

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage:
        return InboundMessage(
            channel=self.name,
            user_id=str(payload.get("from", "unknown")),
            chat_id=str(payload.get("from", "")),
            text=str(payload.get("body") or payload.get("subject") or "").strip(),
            metadata={"subject": payload.get("subject", "")},
        )

    def send_text(self, chat_id: str, text: str, *, subject: str = "Message from Arani") -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound Email send blocked (security.allow_network=false).")
        res = send_smtp_email(
            to=chat_id,
            subject=subject,
            body=text,
            allow_network=self.allow_network,
            transport=self.transport,
        )
        return OutboundMessage(self.name, chat_id, text, bool(res.get("ok")), res.get("error"))


class MatrixChannelAdapter(BaseChannelAdapter):
    name = "matrix"

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage:
        content = payload.get("content") or {}
        return InboundMessage(
            channel=self.name,
            user_id=str(payload.get("sender", "unknown")),
            chat_id=str(payload.get("room_id", "")),
            text=str(content.get("body", "")).strip(),
            metadata={"event_id": payload.get("event_id")},
        )

    def send_text(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound Matrix send blocked (security.allow_network=false).")
        homeserver = os.environ.get("ARANI_MATRIX_HOMESERVER", "").strip().rstrip("/")
        token = os.environ.get("ARANI_MATRIX_TOKEN", "").strip()
        if not homeserver or not token:
            return OutboundMessage(self.name, chat_id, text, False, "ARANI_MATRIX_HOMESERVER or ARANI_MATRIX_TOKEN is not configured.")
        url = f"{homeserver}/_matrix/client/v3/rooms/{chat_id}/send/m.room.message"
        body = {"msgtype": "m.text", "body": text[:4000]}
        if self.transport is not None:
            self.transport("POST", url, body)
            return OutboundMessage(self.name, chat_id, text, True)
        import requests
        resp = requests.post(url, json=body, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        return OutboundMessage(self.name, chat_id, text, resp.status_code < 400, None if resp.status_code < 400 else f"HTTP {resp.status_code}")


class TeamsChannelAdapter(BaseChannelAdapter):
    name = "teams"

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage:
        sender = payload.get("from") or {}
        conv = payload.get("conversation") or {}
        return InboundMessage(
            channel=self.name,
            user_id=str(sender.get("id", "unknown")),
            chat_id=str(conv.get("id", "")),
            text=str(payload.get("text", "")).strip(),
            metadata={"activity_id": payload.get("id")},
        )

    def send_text(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound Teams send blocked (security.allow_network=false).")
        webhook_url = os.environ.get("ARANI_TEAMS_WEBHOOK_URL", "").strip()
        if not webhook_url:
            return OutboundMessage(self.name, chat_id, text, False, "ARANI_TEAMS_WEBHOOK_URL is not configured.")
        body = {"text": text[:4000]}
        if self.transport is not None:
            self.transport("POST", webhook_url, body)
            return OutboundMessage(self.name, chat_id, text, True)
        import requests
        resp = requests.post(webhook_url, json=body, timeout=15)
        return OutboundMessage(self.name, chat_id, text, resp.status_code < 400, None if resp.status_code < 400 else f"HTTP {resp.status_code}")


class SignalChannelAdapter(BaseChannelAdapter):
    """Signal adapter via signal-cli REST API (ARANI_SIGNAL_API_URL + ARANI_SIGNAL_ACCOUNT)."""

    name = "signal"

    def parse_webhook(self, payload: dict[str, Any]) -> InboundMessage:
        env = payload.get("envelope") or payload
        data_msg = env.get("dataMessage") or {}
        sender = str(env.get("sourceNumber") or env.get("source") or payload.get("sender_id") or "unknown")
        chat_id = str((data_msg.get("groupInfo") or {}).get("groupId") or sender)
        text = str(data_msg.get("message") or payload.get("text") or "").strip()
        return InboundMessage(
            channel=self.name,
            sender_id=sender,
            chat_id=chat_id,
            text=text,
            raw=dict(payload),
        )

    def send_message(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound Signal send blocked (security.allow_network=false).")
        api_url = os.environ.get("ARANI_SIGNAL_API_URL", "").strip().rstrip("/")
        account = os.environ.get("ARANI_SIGNAL_ACCOUNT", "").strip()
        if not api_url or not account:
            return OutboundMessage(self.name, chat_id, text, False, "ARANI_SIGNAL_API_URL or ARANI_SIGNAL_ACCOUNT is not configured.")
        url = f"{api_url}/v2/send"
        body = {"number": account, "recipients": [chat_id], "message": text[:4000]}
        if self.transport is not None:
            self.transport("POST", url, body)
            return OutboundMessage(self.name, chat_id, text, True)
        import requests
        resp = requests.post(url, json=body, timeout=15)
        return OutboundMessage(self.name, chat_id, text, resp.status_code < 400, None if resp.status_code < 400 else f"HTTP {resp.status_code}")


class IMessageChannelAdapter(BaseChannelAdapter):
    """iMessage adapter via external BlueBubbles / imsg HTTP bridge (ARANI_IMESSAGE_BRIDGE_URL)."""

    name = "imessage"

    def parse_webhook(self, payload: dict[str, Any]) -> InboundMessage:
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        sender = str(
            data.get("sender")
            or data.get("from")
            or data.get("sender_id")
            or (data.get("handle") or {}).get("address")
            or "unknown"
        )
        chat_id = str(data.get("chatGuid") or data.get("chat_id") or sender)
        text = str(data.get("text") or "").strip()
        is_group = bool(data.get("isGroup") or data.get("is_group") or ";+;" in chat_id)
        return InboundMessage(
            channel=self.name,
            sender_id=sender,
            chat_id=chat_id,
            text=text,
            raw=dict(payload),
            is_group=is_group,
            mentioned=bool(data.get("mentioned") or payload.get("mentioned")),
        )

    def send_message(self, chat_id: str, text: str) -> OutboundMessage:
        if not self.allow_network:
            return OutboundMessage(self.name, chat_id, text, False, "Outbound iMessage send blocked (security.allow_network=false).")
        bridge_url = os.environ.get("ARANI_IMESSAGE_BRIDGE_URL", "").strip().rstrip("/")
        if not bridge_url:
            return OutboundMessage(self.name, chat_id, text, False, "ARANI_IMESSAGE_BRIDGE_URL is not configured.")
        url = f"{bridge_url}/send"
        body = {"chat_id": chat_id, "text": text[:4000]}
        if self.transport is not None:
            self.transport("POST", url, body)
            return OutboundMessage(self.name, chat_id, text, True)
        import requests
        resp = requests.post(url, json=body, timeout=15)
        return OutboundMessage(self.name, chat_id, text, resp.status_code < 400, None if resp.status_code < 400 else f"HTTP {resp.status_code}")


class ChannelPairingStore:
    """One-time DM pairing codes and approved sender allowlist per channel."""

    def __init__(self, store_path: str | Path | None = None) -> None:
        self._path = Path(store_path) if store_path else None
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, str, float]] = {}  # code -> (channel, sender_id, expires_at)
        self._paired: dict[str, set[str]] = {}
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            for ch, ids in (raw.get("paired") or {}).items():
                self._paired[str(ch)] = {str(x) for x in (ids or [])}
        except Exception:
            pass

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = {"paired": {ch: sorted(ids) for ch, ids in self._paired.items()}}
        self._path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def is_paired(self, channel: str, sender_id: str) -> bool:
        with self._lock:
            return str(sender_id) in self._paired.get(channel.lower(), set())

    def unpair(self, channel: str, sender_id: str) -> bool:
        """Remove a local pairing and invalidate any outstanding code for that sender."""
        ch, sid = channel.lower(), str(sender_id)
        with self._lock:
            before = len(self._pending)
            self._pending = {key: value for key, value in self._pending.items() if value[:2] != (ch, sid)}
            if sid not in self._paired.get(ch, set()):
                return len(self._pending) != before
            self._paired[ch].remove(sid)
            self._save()
            return True

    def issue_code(self, channel: str, sender_id: str, ttl_seconds: int = 600) -> str:
        ch = channel.lower()
        sid = str(sender_id)
        now = time.time()
        with self._lock:
            for code, (c_ch, c_sid, exp) in list(self._pending.items()):
                if exp <= now:
                    self._pending.pop(code, None)
                elif c_ch == ch and c_sid == sid:
                    return code
            code = secrets.token_hex(3).upper()
            while code in self._pending:
                code = secrets.token_hex(3).upper()
            self._pending[code] = (ch, sid, now + max(60, int(ttl_seconds)))
            return code

    def approve_code(self, code: str) -> tuple[str, str] | None:
        clean = str(code or "").strip().upper()
        now = time.time()
        with self._lock:
            matched = next((c for c in self._pending if hmac.compare_digest(c, clean)), None)
            if not matched:
                return None
            ch, sid, exp = self._pending.pop(matched)
            if exp <= now:
                return None
            self._paired.setdefault(ch, set()).add(sid)
            self._save()
            return (ch, sid)


class ChannelRegistry:
    """Routes inbound messages from configured messaging channels into AraniGatewayHub."""

    def __init__(self, *, allow_network: bool = False, pairing_store_path: str | Path | None = None):
        self.allow_network = bool(allow_network)
        self.pairing_store = ChannelPairingStore(pairing_store_path)
        self.adapters: dict[str, BaseChannelAdapter] = {
            "telegram": TelegramChannelAdapter(allow_network=self.allow_network),
            "whatsapp": WhatsAppChannelAdapter(allow_network=self.allow_network),
            "discord": DiscordChannelAdapter(allow_network=self.allow_network),
            "slack": SlackChannelAdapter(allow_network=self.allow_network),
            "email": EmailChannelAdapter(allow_network=self.allow_network),
            "matrix": MatrixChannelAdapter(allow_network=self.allow_network),
            "teams": TeamsChannelAdapter(allow_network=self.allow_network),
            "signal": SignalChannelAdapter(allow_network=self.allow_network),
            "imessage": IMessageChannelAdapter(allow_network=self.allow_network),
        }

    def register(self, adapter: BaseChannelAdapter) -> None:
        self.adapters[adapter.name] = adapter

    def list_channels(self) -> list[dict[str, Any]]:
        return [
            {
                "name": name,
                "network_enabled": adapter.allow_network,
                "configured": self._is_configured(name),
            }
            for name, adapter in self.adapters.items()
        ]

    @staticmethod
    def _is_configured(name: str) -> bool:
        if name == "telegram":
            return bool(os.environ.get("ARANI_TELEGRAM_BOT_TOKEN", "").strip())
        if name == "whatsapp":
            return bool(
                (
                    os.environ.get("ARANI_WHATSAPP_TOKEN", "").strip()
                    and os.environ.get("ARANI_WHATSAPP_PHONE_ID", "").strip()
                )
                or os.environ.get("ARANI_WHATSAPP_BRIDGE_URL", "").strip()
            )
        if name == "signal":
            return bool(
                os.environ.get("ARANI_SIGNAL_API_URL", "").strip()
                and os.environ.get("ARANI_SIGNAL_ACCOUNT", "").strip()
            )
        if name == "imessage":
            return bool(os.environ.get("ARANI_IMESSAGE_BRIDGE_URL", "").strip())
        return True

    def handle_webhook(self, channel: str, payload: dict[str, Any], gateway_hub) -> dict[str, Any]:
        ch_key = channel.lower()
        adapter = self.adapters.get(ch_key)
        if adapter is None:
            raise KeyError(f"Unsupported channel: {channel}")
        inbound = adapter.parse_webhook(payload)
        cfg = getattr(gateway_hub, "config", None) or {}
        channels_cfg = cfg.get("channels") or {}
        ch_cfg = channels_cfg.get(ch_key) or {}

        # Group requireMention guard (matches OpenClaw default)
        require_mention = ch_cfg.get("require_mention", channels_cfg.get("require_mention", True))
        if inbound.is_group and require_mention and not inbound.mentioned:
            return {"channel": channel, "status": "ignored", "reason": "Group message did not mention bot."}

        if ch_key == "telegram":
            raw_ids = ch_cfg.get("allowed_user_ids") or []
            allowed_ids: set[int] = set()
            for item in raw_ids:
                try:
                    allowed_ids.add(int(item))
                except (TypeError, ValueError):
                    continue
            try:
                sender_int = int(inbound.sender_id)
            except (TypeError, ValueError):
                sender_int = None
            if not allowed_ids or sender_int not in allowed_ids:
                logger.warning(
                    "Ignored Telegram message from unauthorized user_id=%s at %s",
                    inbound.sender_id,
                    datetime.now(timezone.utc).isoformat(),
                )
                return {"channel": channel, "status": "ignored", "reason": "Unauthorized user."}
        else:
            dm_policy = str(ch_cfg.get("dm_policy", channels_cfg.get("dm_policy", "open"))).strip().lower()
            raw_allowed = {str(x) for x in (ch_cfg.get("allowed_user_ids") or [])}
            sender_str = str(inbound.sender_id)
            if dm_policy == "allowlist" and sender_str not in raw_allowed:
                return {"channel": channel, "status": "ignored", "reason": "Unauthorized user."}
            if dm_policy == "pairing" and sender_str not in raw_allowed and not self.pairing_store.is_paired(ch_key, sender_str):
                code = self.pairing_store.issue_code(ch_key, sender_str)
                if self.allow_network:
                    adapter.send_message(inbound.chat_id, f"Pairing required. Ask the Arani owner to approve code: {code}")
                return {
                    "channel": channel,
                    "status": "pairing_required",
                    "pairing_code": code,
                    "sender_id": sender_str,
                }
        if not inbound.text:
            return {"channel": channel, "status": "ignored", "reason": "Empty message text."}
        if hasattr(gateway_hub, "handle_message"):
            outcome = gateway_hub.handle_message(inbound.text, channel.lower(), inbound.sender_id or inbound.chat_id)
        else:
            try:
                outcome = gateway_hub.handle_request(inbound.text, conversation_id=f"{channel.lower()}:{inbound.chat_id}")
            except TypeError:
                outcome = gateway_hub.handle_request(inbound.text)
        reply_text = str(outcome.get("answer") or "Processed.")
        chunks = outcome.get("chunks") if channel.lower() == "telegram" else None
        if chunks:
            outbound = None
            for chunk in chunks:
                outbound = adapter.send_message(inbound.chat_id, chunk)
        else:
            outbound = adapter.send_message(inbound.chat_id, reply_text)
        return {
            "channel": channel,
            "chat_id": inbound.chat_id,
            "intent": outcome.get("intent"),
            "answer": reply_text,
            "delivered": outbound.delivered,
            "delivery_error": outbound.error,
        }
