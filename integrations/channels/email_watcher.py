"""Gmail Pub/Sub payload parser and fail-closed IMAP email watcher."""

from __future__ import annotations

import base64
import binascii
import email
from email.header import decode_header
from email.message import Message
import imaplib
import json
import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)


def parse_gmail_pubsub_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Decode a Gmail Pub/Sub push notification payload into a JSON dict.

    Expects ``payload["message"]["data"]`` to be base64-encoded UTF-8 JSON
    (e.g. ``{"emailAddress": "...", "historyId": "..."}``). Raises ``ValueError``
    on any malformed or non-object payload.
    """
    if not isinstance(payload, dict):
        raise ValueError("Pub/Sub payload must be a JSON object.")

    message = payload.get("message")
    if not isinstance(message, dict):
        raise ValueError("Pub/Sub payload missing 'message' object.")

    data_b64 = message.get("data")
    if not isinstance(data_b64, str) or not data_b64.strip():
        raise ValueError("Pub/Sub payload missing base64 'message.data'.")

    raw = data_b64.strip()
    padded = raw + "=" * (-len(raw) % 4)
    try:
        if "-" in raw or "_" in raw:
            decoded_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
        else:
            decoded_bytes = base64.b64decode(padded.encode("ascii"), validate=True)
        decoded_text = decoded_bytes.decode("utf-8")
        decoded_json = json.loads(decoded_text)
    except (binascii.Error, UnicodeEncodeError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Invalid Gmail Pub/Sub base64 JSON data: {exc}") from exc

    if not isinstance(decoded_json, dict):
        raise ValueError("Decoded Gmail Pub/Sub 'message.data' must be a JSON object.")

    return decoded_json


def _decode_mime_header(value: str | None) -> str:
    """Decode an RFC 2047 MIME-encoded email header into a plain string."""
    if not value:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(charset or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts)


def _extract_body_preview(msg: Message, max_chars: int = 500) -> str:
    """Extract a plain-text preview from an email Message."""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")).lower():
                payload = part.get_payload(decode=True)
                if isinstance(payload, bytes):
                    charset = part.get_content_charset() or "utf-8"
                    return payload.decode(charset, errors="replace").strip()[:max_chars]
        return ""

    payload = msg.get_payload(decode=True)
    if isinstance(payload, bytes):
        charset = msg.get_content_charset() or "utf-8"
        return payload.decode(charset, errors="replace").strip()[:max_chars]
    text = msg.get_payload()
    return text.strip()[:max_chars] if isinstance(text, str) else ""


class IMAPWatcher:
    """Fail-closed IMAP watcher that polls UNSEEN messages when explicitly enabled."""

    def __init__(
        self,
        host: str = "",
        user: str = "",
        password: str = "",
        *,
        allow_network: bool = False,
        handler: Callable[[str, str, dict[str, Any]], Any] | None = None,
        mailbox: str = "INBOX",
    ) -> None:
        self.host = host
        self.user = user
        self.password = password
        self.allow_network = allow_network
        self.handler = handler
        self.mailbox = mailbox

    def poll_once(self) -> list[dict[str, Any]]:
        """Poll for UNSEEN emails once. Returns [] when disabled or unconfigured."""
        if not self.allow_network:
            logger.debug("IMAPWatcher disabled (allow_network=False).")
            return []
        if not (self.host and self.user and self.password):
            logger.warning("IMAPWatcher missing host/user/password; skipping poll.")
            return []

        results: list[dict[str, Any]] = []
        conn: imaplib.IMAP4_SSL | None = None
        try:
            conn = imaplib.IMAP4_SSL(self.host)
            conn.login(self.user, self.password)
            conn.select(self.mailbox)
            status, data = conn.search(None, "UNSEEN")
            if status != "OK" or not data or not data[0]:
                return []

            for msg_id in data[0].split():
                fetch_status, msg_data = conn.fetch(msg_id, "(RFC822)")
                if fetch_status != "OK" or not msg_data:
                    continue
                raw_bytes = next(
                    (item[1] for item in msg_data if isinstance(item, tuple) and isinstance(item[1], bytes)),
                    None,
                )
                if raw_bytes is None:
                    continue

                parsed = email.message_from_bytes(raw_bytes)
                item: dict[str, Any] = {
                    "id": msg_id.decode("ascii", errors="replace") if isinstance(msg_id, bytes) else str(msg_id),
                    "subject": _decode_mime_header(parsed.get("Subject")),
                    "from": _decode_mime_header(parsed.get("From")),
                    "to": _decode_mime_header(parsed.get("To")),
                    "date": _decode_mime_header(parsed.get("Date")),
                    "message_id": _decode_mime_header(parsed.get("Message-ID")),
                    "preview": _extract_body_preview(parsed),
                }
                results.append(item)
                if self.handler is not None:
                    self.handler("imap", "email.received", item)
        finally:
            if conn is not None:
                try:
                    conn.logout()
                except Exception:
                    pass

        return results


def search_imap_messages(
    host: str,
    user: str,
    password: str,
    *,
    allow_network: bool = False,
    query: str = "ALL",
    limit: int = 10,
    mailbox: str = "INBOX",
) -> dict[str, Any]:
    """Search and summarize IMAP messages (headers, preview, attachments). Fail-closed when allow_network=False."""
    if not allow_network:
        return {"ok": False, "error": "IMAP read blocked (security.allow_network=false).", "messages": []}
    if not (host and user and password):
        return {"ok": False, "error": "IMAP credentials missing. Run `/connect imap` first.", "messages": []}

    safe_limit = min(max(int(limit or 10), 1), 30)
    clean_q = " ".join(str(query or "ALL").strip().split())
    if not clean_q or any(ch in clean_q for ch in ("\r", "\n", "\x00")):
        clean_q = "ALL"

    # Support friendly text queries by wrapping as IMAP TEXT search when not already an IMAP keyword
    upper_head = clean_q.split(" ", 1)[0].upper()
    imap_criteria = clean_q if upper_head in {"ALL", "UNSEEN", "SEEN", "FROM", "SUBJECT", "TEXT", "SINCE", "BEFORE"} else f'TEXT "{clean_q.replace(chr(34), "")}"'

    conn: imaplib.IMAP4_SSL | None = None
    messages: list[dict[str, Any]] = []
    try:
        conn = imaplib.IMAP4_SSL(host)
        conn.login(user, password)
        conn.select(mailbox, readonly=True)
        status, data = conn.search(None, imap_criteria)
        if status != "OK" or not data or not data[0]:
            return {"ok": True, "messages": []}

        ids = data[0].split()[-safe_limit:]
        for msg_id in reversed(ids):
            fetch_status, msg_data = conn.fetch(msg_id, "(RFC822)")
            if fetch_status != "OK" or not msg_data:
                continue
            raw_bytes = next(
                (item[1] for item in msg_data if isinstance(item, tuple) and isinstance(item[1], bytes)),
                None,
            )
            if raw_bytes is None:
                continue
            parsed = email.message_from_bytes(raw_bytes)
            attachments = [
                _decode_mime_header(part.get_filename())
                for part in parsed.walk()
                if part.get_filename()
            ] if parsed.is_multipart() else []
            messages.append({
                "id": msg_id.decode("ascii", errors="replace") if isinstance(msg_id, bytes) else str(msg_id),
                "subject": _decode_mime_header(parsed.get("Subject")),
                "from": _decode_mime_header(parsed.get("From")),
                "date": _decode_mime_header(parsed.get("Date")),
                "message_id": _decode_mime_header(parsed.get("Message-ID")),
                "preview": _extract_body_preview(parsed, max_chars=600),
                "attachments": [a for a in attachments if a],
            })
        return {"ok": True, "messages": messages}
    except Exception as exc:
        return {"ok": False, "error": f"IMAP search failed: {exc}", "messages": []}
    finally:
        if conn is not None:
            try:
                conn.logout()
            except Exception:
                pass
