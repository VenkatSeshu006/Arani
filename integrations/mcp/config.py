"""Configuration for explicitly enabled MCP servers."""

from dataclasses import dataclass, field
import re


@dataclass
class MCPServerConfig:
    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] | None = None
    cwd: str | None = None
    enabled: bool = True
    allowed_tools: list[str] = field(default_factory=list)
    trusted_read_only_tools: list[str] = field(default_factory=list)
    transport: str = "stdio"
    url: str | None = None

    def __post_init__(self):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", self.name):
            raise ValueError(f"Invalid MCP server name: {self.name}")
        if self.transport not in {"stdio", "http"}:
            raise ValueError(f"Unsupported MCP transport: {self.transport}")
        if self.transport == "http":
            if not isinstance(self.url, str) or not self.url.strip().startswith(("http://", "https://")):
                raise ValueError("HTTP MCP server requires a valid http(s):// url")
        elif not isinstance(self.command, str) or not self.command.strip():
            raise ValueError("MCP server command must be a non-empty string")
        if not isinstance(self.args, list) or not all(
            isinstance(arg, str) for arg in self.args
        ):
            raise TypeError("MCP server args must be a list of strings")
        if self.env is not None and not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in self.env.items()
        ):
            raise TypeError("MCP environment variables must be strings")
        if not isinstance(self.enabled, bool):
            raise TypeError("MCP enabled must be a boolean")
        if self.allowed_tools is None:
            self.allowed_tools = []
        if not isinstance(self.allowed_tools, list) or not all(
            isinstance(tool, str) and tool.strip()
            for tool in self.allowed_tools
        ):
            raise TypeError("allowed_tools must be a list of non-empty strings")
        if len(self.allowed_tools) != len(set(self.allowed_tools)):
            raise ValueError("allowed_tools must not contain duplicates")

        if not isinstance(self.trusted_read_only_tools, list) or not all(
            isinstance(tool, str) and tool.strip()
            for tool in self.trusted_read_only_tools
        ):
            raise TypeError(
                "trusted_read_only_tools must be a list of non-empty strings"
            )
        if len(self.trusted_read_only_tools) != len(set(self.trusted_read_only_tools)):
            raise ValueError("trusted_read_only_tools must not contain duplicates")
        if not set(self.trusted_read_only_tools).issubset(set(self.allowed_tools)):
            raise ValueError(
                "trusted_read_only_tools must be a subset of allowed_tools"
            )

    @classmethod
    def from_dict(cls, data: dict):
        if not isinstance(data, dict):
            raise TypeError("MCP server configuration must be a dictionary")
        return cls(**data)
