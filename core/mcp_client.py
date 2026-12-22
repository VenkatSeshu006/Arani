"""
Arani Remote MCP Client — connects to remote MCP servers over HTTP/SSE.

Supports:
  - stdio (subprocess) servers — existing pattern
  - http (SSE streaming) remote servers

Usage:
    client = RemoteMCPClient("http://localhost:3000/mcp")
    tools = client.list_tools()
    result = client.call_tool("read_file", {"path": "..."})
"""

import json
import urllib.request
import urllib.parse
from typing import Any


class RemoteMCPClient:
    """HTTP/SSE MCP client. No external deps — pure urllib."""

    def __init__(self, base_url: str, timeout: int = 15, bearer_token: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.bearer_token = bearer_token
        self._req_id = 0

    def _post(self, path: str, payload: dict) -> dict:
        url = f"{self.base_url}{path}" if path else self.base_url
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Arani/0.1",
            "Accept": "application/json, text/event-stream",
        }
        if self.bearer_token:
            headers["Authorization"] = f"Bearer {self.bearer_token}"
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                if "data:" in raw and not raw.startswith("{"):
                    for line in reversed(raw.splitlines()):
                        if line.startswith("data:"):
                            return json.loads(line[5:].strip())
                return json.loads(raw) if raw else {}
        except Exception as exc:
            return {"error": str(exc)}

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        self._req_id += 1
        return self._post("", {"jsonrpc": "2.0", "id": self._req_id, "method": method, "params": params or {}})

    def list_tools(self) -> list[dict]:
        """Return list of tool definitions via JSON-RPC 2.0 or REST /tools/list."""
        rpc_resp = self._rpc("tools/list")
        if "result" in rpc_resp and isinstance(rpc_resp["result"], dict):
            return rpc_resp["result"].get("tools", [])
        resp = self._post("/tools/list", {})
        return resp.get("tools", [])

    def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        """Call a tool via JSON-RPC 2.0 or REST /tools/call."""
        rpc_resp = self._rpc("tools/call", {"name": tool_name, "arguments": arguments})
        if "result" in rpc_resp:
            res = rpc_resp["result"]
            if isinstance(res, dict) and res.get("isError") is True:
                raise RuntimeError("MCP server reported a tool failure")
            return res.get("content", res) if isinstance(res, dict) else res
        if "error" in rpc_resp and "tools/call" not in str(rpc_resp["error"]):
            raise RuntimeError(f"MCP tool error: {rpc_resp['error']}")
        resp = self._post("/tools/call", {"name": tool_name, "arguments": arguments})
        if "error" in resp:
            raise RuntimeError(f"MCP tool error: {resp['error']}")
        return resp.get("content", resp)

    def health(self) -> bool:
        """Check if the remote MCP server is reachable."""
        try:
            resp = self._post("/health", {})
            return "error" not in resp
        except Exception:
            return False
