"""Persistent multi-server MCP manager with a background event loop."""

import asyncio
import os
import threading

from core.mcp_client import RemoteMCPClient
from integrations.mcp.client import MCPClient
from integrations.mcp.config import MCPServerConfig


class _HTTPMCPClientAdapter:
    """Async adapter wrapping RemoteMCPClient for MCPServerConfig(transport='http')."""

    def __init__(self, config: MCPServerConfig, timeout: int = 15):
        self._allowed = set(config.allowed_tools)
        env_cfg = config.env or {}
        token_var = env_cfg.get("BEARER_TOKEN_ENV", "")
        token = os.environ.get(token_var, "") if token_var else env_cfg.get("BEARER_TOKEN", "")
        self._remote = RemoteMCPClient(config.url or "", timeout=timeout, bearer_token=token or None)

    async def connect(self):
        tools = await asyncio.to_thread(self._remote.list_tools)
        if not tools or not any(isinstance(tool, dict) and tool.get("name") in self._allowed
                                for tool in tools):
            raise RuntimeError("No permitted MCP tools discovered. Check credentials and allowed_tools.")

    async def disconnect(self):
        return None

    async def list_tools(self):
        return await asyncio.to_thread(self._remote.list_tools)

    async def call_tool(self, tool_name, arguments):
        return await asyncio.to_thread(self._remote.call_tool, tool_name, arguments)


class MCPManager:
    def __init__(self, servers: list[MCPServerConfig], operation_timeout=60):
        names = [server.name for server in servers]
        if len(names) != len(set(names)):
            raise ValueError("MCP server names must be unique")
        if operation_timeout <= 0:
            raise ValueError("operation_timeout must be positive")

        self.configs = {
            server.name: server for server in servers if server.enabled
        }
        self.operation_timeout = operation_timeout
        self._clients = {}
        self._status = {
            name: {
                "connected": False,
                "state": "disconnected",
                "error": None,
            }
            for name in self.configs
        }
        self._loop = None
        self._thread = None
        self._ready = threading.Event()
        self._started = False

    def _loop_worker(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._ready.set()

        try:
            loop.run_forever()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()

            if pending:
                loop.run_until_complete(
                    asyncio.gather(*pending, return_exceptions=True)
                )

            loop.close()

    def _submit(self, coroutine):
        if not self._started or self._loop is None:
            coroutine.close()
            raise RuntimeError("MCP manager is not started")

        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        try:
            return future.result(timeout=self.operation_timeout)
        except Exception:
            future.cancel()
            raise

    async def _connect_server(self, name):
        config = self.configs[name]

        old_client = self._clients.pop(name, None)
        if old_client is not None:
            try:
                await old_client.disconnect()
            except Exception:
                pass

        self._status[name] = {
            "connected": False,
            "state": "connecting",
            "error": None,
        }

        client = (
            _HTTPMCPClientAdapter(config, timeout=min(int(self.operation_timeout), 30))
            if config.transport == "http"
            else MCPClient(config)
        )

        try:
            await client.connect()
            self._clients[name] = client
            self._status[name] = {
                "connected": True,
                "state": "connected",
                "error": None,
            }
        except Exception as exc:
            self._status[name] = {
                "connected": False,
                "state": "failed",
                "error": str(exc),
            }

        return self._status[name].copy()

    async def _connect_all(self):
        for name in self.configs:
            await self._connect_server(name)

    async def _disconnect_server(self, name):
        client = self._clients.pop(name, None)

        if client is not None:
            try:
                await client.disconnect()
            except Exception as exc:
                self._status[name] = {
                    "connected": False,
                    "state": "failed",
                    "error": f"Disconnect failed: {exc}",
                }
                return self._status[name].copy()

        self._status[name] = {
            "connected": False,
            "state": "disconnected",
            "error": None,
        }
        return self._status[name].copy()

    async def _disconnect_all(self):
        for name in list(self.configs):
            await self._disconnect_server(name)

    def start(self):
        if self._started:
            return self.status()

        self._ready.clear()
        self._thread = threading.Thread(
            target=self._loop_worker,
            name="Arani-MCP-EventLoop",
            daemon=True,
        )
        self._thread.start()

        if not self._ready.wait(timeout=10):
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            self._thread = None
            self._loop = None
            raise RuntimeError("MCP event loop failed to start")

        self._started = True

        try:
            self._submit(self._connect_all())
        except Exception:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
            self._started = False
            self._loop = None
            self._thread = None
            raise

        return self.status()

    def reconnect(self, server_name):
        if server_name not in self.configs:
            raise ValueError(f"Unknown MCP server: {server_name}")

        self._submit(self._connect_server(server_name))
        return self.status()[server_name]

    def disconnect(self, server_name):
        if server_name not in self.configs:
            raise ValueError(f"Unknown MCP server: {server_name}")

        self._submit(self._disconnect_server(server_name))
        return self.status()[server_name]

    def stop(self):
        if not self._started:
            return

        try:
            self._submit(self._disconnect_all())
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)

            if self._thread.is_alive():
                raise RuntimeError("MCP event loop did not stop within 5 seconds")

            self._started = False
            self._loop = None
            self._thread = None

    def status(self):
        return {
            name: details.copy()
            for name, details in self._status.items()
        }

    def list_tools(self, server_name):
        client = self._clients.get(server_name)
        if client is None:
            raise RuntimeError(
                f"MCP server '{server_name}' is not connected"
            )

        tools = self._submit(client.list_tools())
        config = self.configs[server_name]
        allowed = set(config.allowed_tools)

        return [
            tool for tool in tools
            if tool["name"] in allowed
        ]

    def discover_tools(self):
        discovered = {}
        for server_name in self._clients:
            discovered[server_name] = self.list_tools(server_name)
        return discovered

    def call_tool(self, server_name, tool_name, arguments):
        client = self._clients.get(server_name)
        if client is None:
            raise RuntimeError(
                f"MCP server '{server_name}' is not connected"
            )

        config = self.configs[server_name]
        if tool_name not in config.allowed_tools:
            raise PermissionError(
                f"Tool '{tool_name}' is not allowed on '{server_name}'"
            )

        available = {
            tool["name"] for tool in self.list_tools(server_name)
        }
        if tool_name not in available:
            raise PermissionError(
                f"Tool '{tool_name}' was not discovered or is not permitted"
            )

        return self._submit(client.call_tool(tool_name, arguments))
