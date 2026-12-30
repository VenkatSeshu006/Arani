"""Per-agent isolated directory store for persona, model config, auth, and session state."""

from __future__ import annotations

import json
import base64
import os
import tempfile
import re
from pathlib import Path
from typing import Any

ARANI_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_AGENTS_BASE_DIR = ARANI_ROOT / "data" / "agents"

_VALID_AGENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$")
_FORBIDDEN_SUBSTRINGS = ("..", "/", "\\", "\x00", ":")


def sanitize_agent_id(agent_id: str) -> str:
    """Validate and sanitize an agent identifier, rejecting path traversal."""
    if not isinstance(agent_id, str):
        raise ValueError("agent_id must be a non-empty string.")

    cleaned = agent_id.strip()
    if not cleaned:
        raise ValueError("agent_id must be a non-empty string.")

    for forbidden in _FORBIDDEN_SUBSTRINGS:
        if forbidden in cleaned:
            raise ValueError(f"Invalid agent_id '{agent_id}': forbidden sequence '{forbidden}'.")

    if cleaned.startswith(".") or not _VALID_AGENT_ID_RE.match(cleaned):
        raise ValueError(
            f"Invalid agent_id '{agent_id}': must start with an alphanumeric character "
            "and contain only letters, digits, '.', '_', '-', or spaces (max 128 chars)."
        )

    sanitized = re.sub(r"\s+", "_", cleaned)
    if sanitized in {".", ".."}:
        raise ValueError(f"Invalid agent_id '{agent_id}'.")
    return sanitized


class AgentDirectoryStore:
    """Isolated per-agent directory under data/agents/<sanitized_agent_id>/."""

    def __init__(self, agent_id: str, base_dir: str | Path | None = None):
        self.agent_id = agent_id.strip() if isinstance(agent_id, str) else ""
        self.sanitized_agent_id = sanitize_agent_id(agent_id)
        resolved_base = (
            Path(base_dir).resolve() if base_dir is not None else DEFAULT_AGENTS_BASE_DIR.resolve()
        )
        candidate = (resolved_base / self.sanitized_agent_id).resolve()

        # Defense-in-depth containment check against path traversal.
        if candidate.parent != resolved_base or candidate == resolved_base:
            raise ValueError(f"agent_id '{agent_id}' escapes base directory.")

        self.base_dir: Path = resolved_base
        self.agent_dir: Path = candidate
        self.soul_path: Path = self.agent_dir / "SOUL.md"
        self.agents_path: Path = self.agent_dir / "AGENTS.md"
        self.models_path: Path = self.agent_dir / "models.json"
        self.auth_path: Path = self.agent_dir / "auth.json"
        self.session_state_path: Path = self.agent_dir / "session_state.json"

    def ensure_initialized(self) -> Path:
        """Create the agent directory and default files if missing."""
        self.agent_dir.mkdir(parents=True, exist_ok=True)

        if not self.soul_path.exists():
            self.soul_path.write_text(
                f"# SOUL.md - {self.sanitized_agent_id}\n\n"
                "Agent persona, tone, and core behavioral guidelines.\n",
                encoding="utf-8",
            )

        if not self.agents_path.exists():
            self.agents_path.write_text(
                f"# AGENTS.md - {self.sanitized_agent_id}\n\n"
                "Agent operating instructions and workspace conventions.\n",
                encoding="utf-8",
            )

        for json_path in (self.models_path, self.auth_path, self.session_state_path):
            if not json_path.exists():
                json_path.write_text("{}\n", encoding="utf-8")

        return self.agent_dir

    def _read_json_dict(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def _write_json_dict(self, path: Path, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise TypeError("Expected a dict for JSON store payload.")
        self.agent_dir.mkdir(parents=True, exist_ok=True)
        encoded = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode()
        with tempfile.NamedTemporaryFile(dir=self.agent_dir, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(encoded)
        try:
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

    def _auth_profiles(self):
        if not self.auth_path.exists():
            return {}
        stored = json.loads(self.auth_path.read_text(encoding="utf-8"))
        if isinstance(stored, dict) and stored.get("format") == "windows-dpapi-v1":
            if os.name != "nt":
                raise RuntimeError("This authentication store needs its original Windows account.")
            import win32crypt
            protected = base64.b64decode(stored["payload"], validate=True)
            _, data = win32crypt.CryptUnprotectData(protected, self.sanitized_agent_id.encode(), None, None, 1)
            stored = json.loads(data)
        if not isinstance(stored, dict):
            raise ValueError("Invalid agent authentication store.")
        return stored

    def get_model_config(self) -> dict[str, Any]:
        """Return this agent's model configuration from models.json."""
        return self._read_json_dict(self.models_path)

    def set_model_config(self, data: dict[str, Any]) -> None:
        """Persist this agent's model configuration to models.json."""
        self._write_json_dict(self.models_path, data)

    def get_auth_profile(self, provider: str) -> dict[str, Any] | None:
        """Return this agent's auth profile for `provider`, or None if absent."""
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string.")
        key = provider.strip()
        profiles = self._auth_profiles()
        profile = profiles.get(key)
        return dict(profile) if isinstance(profile, dict) else None

    def set_auth_profile(self, provider: str, data: dict[str, Any]) -> None:
        """Store this agent's auth profile for `provider` in auth.json."""
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("provider must be a non-empty string.")
        if not isinstance(data, dict):
            raise TypeError("Auth profile data must be a dict.")
        key = provider.strip()
        profiles = self._auth_profiles()
        profiles[key] = dict(data)
        if os.name == "nt":
            import win32crypt
            protected = win32crypt.CryptProtectData(
                json.dumps(profiles).encode(), "Arani agent profiles",
                self.sanitized_agent_id.encode(), None, None, 1)
            profiles = {"format": "windows-dpapi-v1", "payload": base64.b64encode(protected).decode("ascii")}
        self._write_json_dict(self.auth_path, profiles)

    def get_session_state(self) -> dict[str, Any]:
        """Return this agent's persisted session state from session_state.json."""
        return self._read_json_dict(self.session_state_path)

    def set_session_state(self, data: dict[str, Any]) -> None:
        """Persist this agent's session state to session_state.json."""
        self._write_json_dict(self.session_state_path, data)
