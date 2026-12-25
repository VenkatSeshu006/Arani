"""
arani mcp serve — Expose all registered Arani tools via MCP stdio protocol.

Run: python -m integrations.mcp.server (or python arani.py --mcp-serve)
Clients connect via stdin/stdout using JSON-RPC 2.0.
"""

import inspect
import json
import sys
from pathlib import Path

# Add Arani root to path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.arani_tools import build_registry
from tools.registry import ToolRegistry

_PY_TYPE_TO_JSON = {
    str: "string", "str": "string",
    int: "integer", "int": "integer",
    float: "number", "float": "number",
    bool: "boolean", "bool": "boolean",
    list: "array", "list": "array",
    dict: "object", "dict": "object",
}


def _tool_input_schema(registry: ToolRegistry, name: str) -> dict:
    entry = getattr(registry, "_tools", {}).get(name)
    sig = entry.get("signature") if entry else None
    if sig is None:
        return {"type": "object", "properties": {}}
    properties: dict[str, dict] = {}
    required: list[str] = []
    for pname, param in sig.parameters.items():
        if pname in {"self", "cancel_event"} or param.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        json_type = _PY_TYPE_TO_JSON.get(param.annotation, "string")
        properties[pname] = {"type": json_type}
        if param.default is inspect.Parameter.empty:
            required.append(pname)
    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def _send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _handle(registry: ToolRegistry, request: dict) -> dict | None:
    method = request.get("method", "")
    req_id = request.get("id")
    params = request.get("params", {})

    # JSON-RPC 2.0 notifications (no id) must not receive a response
    if req_id is None and method.startswith("notifications/"):
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        tools = [
            {
                "name": t["name"],
                "description": t.get("description", ""),
                "inputSchema": _tool_input_schema(registry, t["name"]),
            }
            for t in registry.list_tools()
        ]
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}

    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments", {})
        try:
            result = registry.execute(name, args)
            text = json.dumps(result, default=str) if isinstance(result, (dict, list)) else str(result)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": text}]},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": str(exc)},
            }

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "arani-mcp", "version": "1.0.0"},
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    registry = build_registry()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            _send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        response = _handle(registry, request)
        if response is not None:
            _send(response)


if __name__ == "__main__":
    main()
