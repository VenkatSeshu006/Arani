"""
Arani Channel Daemons — persistent polling loops for Telegram, Discord, Slack.

Each daemon is a background thread. Tokens come from env vars only (fail-closed).
Start with: ChannelDaemonManager.start_all()
"""

from datetime import datetime, timezone
import importlib.util
import logging
import os
from pathlib import Path
import threading
import time
from typing import Callable
import yaml

logger = logging.getLogger(__name__)


def has_socket_sdk(provider: str | None = None) -> bool:
    """Return True if an optional WebSocket/Socket-Mode SDK (`discord` or `slack_sdk`) is installed."""
    targets = {
        "discord": ("discord",),
        "slack": ("slack_sdk",),
    }
    if provider is None:
        modules = ("discord", "slack_sdk")
    else:
        modules = targets.get(str(provider).strip().lower(), ())
    return any(importlib.util.find_spec(mod) is not None for mod in modules)


def _load_telegram_allowed_user_ids(config: dict | None = None) -> list[int]:
    """Load channels.telegram.allowed_user_ids from config dict or config.yaml."""
    cfg = config
    if cfg is None:
        cfg_path = Path(__file__).resolve().parents[2] / "config.yaml"
        try:
            cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except Exception:
            cfg = {}
    raw_ids = ((cfg.get("channels") or {}).get("telegram") or {}).get("allowed_user_ids") or []
    result: list[int] = []
    for item in raw_ids:
        try:
            uid = int(item)
        except (TypeError, ValueError):
            continue
        if uid not in result:
            result.append(uid)
    return result


class _BaseDaemon(threading.Thread):
    """Background polling daemon. Subclass and implement _poll_once()."""

    POLL_INTERVAL = 5.0  # seconds

    def __init__(self, name: str, handler: Callable | None = None):
        super().__init__(name=name, daemon=True)
        self._stop_event = threading.Event()
        self.handler = handler

    def stop(self) -> None:
        self._stop_event.set()

    def can_start(self) -> bool:
        return bool(getattr(self, "_token", "").strip())

    def run(self) -> None:
        logger.info("%s starting.", self.name)
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception as exc:
                logger.warning("%s poll error: %s", self.name, exc)
            self._stop_event.wait(self.POLL_INTERVAL)
        logger.info("%s stopped.", self.name)

    def _poll_once(self) -> None:
        raise NotImplementedError


class TelegramDaemon(_BaseDaemon):
    """Long-polls Telegram getUpdates. Token from ARANI_TELEGRAM_BOT_TOKEN."""

    def __init__(self, handler: Callable | None = None, config: dict | None = None):
        super().__init__("TelegramDaemon", handler)
        self._token = os.environ.get("ARANI_TELEGRAM_BOT_TOKEN", "")
        raw_allowed = (
            os.environ.get("ARANI_TELEGRAM_ALLOWED_CHAT_IDS", "").strip()
            or os.environ.get("ARANI_TELEGRAM_CHAT_ID", "").strip()
        )
        self._allowed_chat_ids = {cid.strip() for cid in raw_allowed.split(",") if cid.strip()}
        self._allowed_user_ids = _load_telegram_allowed_user_ids(config)
        self._allowed_user_id_set = set(self._allowed_user_ids)
        self._offset = 0

    def can_start(self) -> bool:
        return bool(self._token.strip()) and bool(self._allowed_user_id_set)

    def _is_chat_allowed(self, chat_id: str) -> bool:
        return not self._allowed_chat_ids or chat_id in self._allowed_chat_ids

    def _is_user_allowed(self, user_id: int | str | None) -> bool:
        if not self._allowed_user_id_set:
            return False
        try:
            return int(user_id) in self._allowed_user_id_set
        except (TypeError, ValueError):
            return False

    def _poll_once(self) -> None:
        if not self._token:
            self._stop_event.wait(60)  # pause until token available
            return
        import urllib.request, json as _json
        url = f"https://api.telegram.org/bot{self._token}/getUpdates?offset={self._offset}&timeout=1"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                data = _json.loads(resp.read())
        except Exception:
            return
        for update in data.get("result", []):
            if update["update_id"] < self._offset:
                continue
            self._offset = update["update_id"] + 1
            cb = update.get("callback_query")
            if isinstance(cb, dict):
                cb_user = (cb.get("from") or {}).get("id")
                owner_id = self._allowed_user_ids[0] if self._allowed_user_ids else None
                try:
                    is_owner = owner_id is not None and int(cb_user) == int(owner_id)
                except (TypeError, ValueError):
                    is_owner = False
                if not is_owner:
                    logger.warning(
                        "Rejected Telegram callback_query from non-owner user_id=%s at %s",
                        cb_user,
                        datetime.now(timezone.utc).isoformat(),
                    )
                    continue
                cb_chat_id = str(((cb.get("message") or {}).get("chat") or {}).get("id", cb_user or ""))
                cb_data = str(cb.get("data") or "").strip()
                if cb_data and self.handler:
                    try:
                        self.handler("telegram_callback", cb_chat_id, cb_data)
                    except Exception as e:
                        logger.warning("Telegram callback handler error: %s", e)
                continue
            msg = update.get("message", {})
            text = msg.get("text", "")
            chat_id = str(msg.get("chat", {}).get("id", ""))
            user_id = (msg.get("from") or {}).get("id")
            if not self._is_user_allowed(user_id):
                logger.warning(
                    "Ignored Telegram message from unauthorized user_id=%s at %s",
                    user_id,
                    datetime.now(timezone.utc).isoformat(),
                )
                continue
            if not self._is_chat_allowed(chat_id):
                logger.warning("Ignored Telegram message from unauthorized chat_id=%s", chat_id)
                continue
            if text and self.handler:
                try:
                    self.handler("telegram", chat_id, text)
                except Exception as e:
                    logger.warning("Telegram handler error: %s", e)


class DiscordDaemon(_BaseDaemon):
    """Polls Discord channel messages. Requires ARANI_DISCORD_BOT_TOKEN (+ optional ARANI_DISCORD_CHANNEL_ID)."""

    POLL_INTERVAL = 10.0

    def __init__(self, handler: Callable | None = None):
        super().__init__("DiscordDaemon", handler)
        self._token = os.environ.get("ARANI_DISCORD_BOT_TOKEN", "")
        self._channel_id = os.environ.get("ARANI_DISCORD_CHANNEL_ID", "").strip()
        self._last_msg_id: str | None = None

    @staticmethod
    def has_socket_sdk() -> bool:
        """Return True if optional `discord` SDK is installed."""
        return has_socket_sdk("discord")

    def start_socket_mode(self) -> bool:
        """Optional WebSocket hook when `discord` is installed; returns False if unavailable."""
        if not self.has_socket_sdk() or not self._token:
            return False
        logger.info("DiscordDaemon socket-mode hook ready via optional `discord` SDK.")
        return True

    def _poll_once(self) -> None:
        if not self._token:
            self._stop_event.wait(60)
            return
        import urllib.request, json as _json
        headers = {"Authorization": f"Bot {self._token}", "User-Agent": "Arani/1.0"}
        if not self._channel_id:
            try:
                req = urllib.request.Request("https://discord.com/api/v10/users/@me/guilds", headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    _json.loads(resp.read())
            except Exception:
                pass
            return
        url = f"https://discord.com/api/v10/channels/{self._channel_id}/messages?limit=10"
        if self._last_msg_id:
            url += f"&after={self._last_msg_id}"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                msgs = _json.loads(resp.read())
            if isinstance(msgs, list):
                for m in reversed(msgs):
                    self._last_msg_id = m.get("id", self._last_msg_id)
                    if m.get("author", {}).get("bot"):
                        continue
                    text = str(m.get("content", "")).strip()
                    if text and self.handler:
                        self.handler("discord", self._channel_id, text)
        except Exception:
            pass


class SlackDaemon(_BaseDaemon):
    """Polls Slack channel history. Requires ARANI_SLACK_BOT_TOKEN (+ optional ARANI_SLACK_CHANNEL_ID)."""

    POLL_INTERVAL = 10.0

    def __init__(self, handler: Callable | None = None):
        super().__init__("SlackDaemon", handler)
        self._token = os.environ.get("ARANI_SLACK_BOT_TOKEN", "")
        self._channel_id = os.environ.get("ARANI_SLACK_CHANNEL_ID", "").strip()
        self._oldest_ts: str = str(time.time())

    @staticmethod
    def has_socket_sdk() -> bool:
        """Return True if optional `slack_sdk` is installed."""
        return has_socket_sdk("slack")

    def start_socket_mode(self) -> bool:
        """Optional Socket-Mode hook when `slack_sdk` + ARANI_SLACK_APP_TOKEN are present."""
        app_token = os.environ.get("ARANI_SLACK_APP_TOKEN", "").strip()
        if not self.has_socket_sdk() or not self._token or not app_token:
            return False
        logger.info("SlackDaemon socket-mode hook ready via optional `slack_sdk`.")
        return True

    def _poll_once(self) -> None:
        if not self._token:
            self._stop_event.wait(60)
            return
        import urllib.request, json as _json
        headers = {"Authorization": f"Bearer {self._token}"}
        if not self._channel_id:
            try:
                req = urllib.request.Request("https://slack.com/api/auth.test", headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    _json.loads(resp.read())
            except Exception:
                pass
            return
        url = f"https://slack.com/api/conversations.history?channel={self._channel_id}&oldest={self._oldest_ts}&limit=10"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = _json.loads(resp.read())
            for m in reversed(data.get("messages", [])):
                ts = str(m.get("ts", ""))
                if ts > self._oldest_ts:
                    self._oldest_ts = ts
                if m.get("bot_id"):
                    continue
                text = str(m.get("text", "")).strip()
                if text and self.handler:
                    self.handler("slack", self._channel_id, text)
        except Exception:
            pass


def deliver_cron_result(
    channel: str,
    chat_id: str,
    text: str,
    *,
    allow_network: bool = False,
    config: dict | None = None,
):
    """Deliver scheduled cron output back to any registered channel (fail-closed)."""
    ch = channel.strip().lower()
    if ch == "cli" and chat_id == "local":
        from integrations.channels.adapters import OutboundMessage
        clean = "".join(c if c.isprintable() else " " for c in text)
        print(f"\n{clean}", flush=True)
        return OutboundMessage(ch, chat_id, clean, True)
    if ch == "telegram":
        allowed_users = {str(uid) for uid in _load_telegram_allowed_user_ids(config)}
        raw_chats = (
            os.environ.get("ARANI_TELEGRAM_ALLOWED_CHAT_IDS", "").strip()
            or os.environ.get("ARANI_TELEGRAM_CHAT_ID", "").strip()
        )
        allowed_chats = {c.strip() for c in raw_chats.split(",") if c.strip()}
        allowed_set = allowed_users | allowed_chats
        if not allowed_set or str(chat_id).strip() not in allowed_set:
            raise PermissionError(f"Refused Telegram cron delivery to unauthorized chat_id={chat_id}")
    from integrations.channels.adapters import ChannelRegistry
    reg = ChannelRegistry(allow_network=allow_network)
    adapter = reg.adapters.get(ch)
    if adapter is None:
        raise ValueError(f"Unsupported delivery channel: {channel}")
    if hasattr(adapter, "send_text"):
        return adapter.send_text(chat_id, text)
    return adapter.send_message(chat_id, text)


class ChannelDaemonManager:
    """Manages lifecycle of all channel daemons."""

    def __init__(self, handler: Callable | None = None, config: dict | None = None):
        self._handler = handler
        self._config = config
        self._daemons: list[_BaseDaemon] = []

    def start_all(self) -> list[str]:
        """Start only daemons with tokens (and Telegram allowlist) configured. Log which started."""
        started = []
        for cls in (TelegramDaemon, DiscordDaemon, SlackDaemon):
            d = cls(handler=self._handler, config=self._config) if cls is TelegramDaemon else cls(handler=self._handler)
            if not d.can_start():
                continue
            d.start()
            self._daemons.append(d)
            started.append(d.name)
        logger.info("Channel daemons started: %s", ", ".join(started) if started else "none")
        return started

    def stop_all(self) -> None:
        for d in self._daemons:
            d.stop()
        self._daemons.clear()

    @property
    def active(self) -> list[str]:
        return [d.name for d in self._daemons if d.is_alive()]
