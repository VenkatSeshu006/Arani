"""Load explicitly enabled MCP servers from Arani configuration."""

import os
from pathlib import Path
from urllib.parse import urlparse

import yaml

from integrations.mcp.config import MCPServerConfig
from integrations.mcp.manager import MCPManager


def _is_loopback_url(url: str | None) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def create_mcp_manager(config_path=None):
    path = Path(config_path) if config_path else (
        Path(__file__).resolve().parents[2] / "config.yaml"
    )

    if not path.exists():
        return None

    with path.open("r", encoding="utf-8") as file:
        root_config = yaml.safe_load(file) or {}

    allow_network = bool((root_config.get("security") or {}).get("allow_network", False))
    mcp_config = root_config.get("mcp", {})
    if not isinstance(mcp_config, dict) or not mcp_config.get("enabled", False):
        return None

    server_entries = mcp_config.get("servers", [])
    if not isinstance(server_entries, list):
        raise ValueError("mcp.servers must be a list")

    def _has_required_token(item: MCPServerConfig) -> bool:
        token_var = (item.env or {}).get("BEARER_TOKEN_ENV", "")
        return not token_var or bool(os.environ.get(token_var, "").strip())

    configs = [MCPServerConfig.from_dict(entry) for entry in server_entries]
    enabled_configs = [
        item for item in configs
        if item.enabled
        and (item.transport != "http" or _is_loopback_url(item.url) or allow_network)
        and _has_required_token(item)
    ]

    if not enabled_configs:
        return None

    timeout = mcp_config.get("operation_timeout", 60)
    if not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError("mcp.operation_timeout must be positive")

    return MCPManager(enabled_configs, operation_timeout=timeout)
