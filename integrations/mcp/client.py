"""Asynchronous MCP stdio client with task-owned connection lifecycle."""

import asyncio

from mcp.client import Client
from mcp.client.stdio import StdioServerParameters


class MCPClient:
    def __init__(self, config):
        self.config = config
        self._client = None
        self._task = None
        self._queue = None
        self._ready = None

    async def connect(self):
        if self._task is not None and not self._task.done():
            return

        params = StdioServerParameters(
            command=self.config.command,
            args=self.config.args,
            env=self.config.env,
            cwd=self.config.cwd,
        )

        self._queue = asyncio.Queue()
        self._ready = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._run(params))

        try:
            await self._ready
        except Exception:
            if self._task is not None:
                await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
            self._queue = None
            self._ready = None
            raise

    async def _run(self, params):
        try:
            async with Client(params) as client:
                self._client = client

                if not self._ready.done():
                    self._ready.set_result(True)

                while True:
                    method, args, kwargs, response = await self._queue.get()

                    if method is None:
                        if not response.done():
                            response.set_result(True)
                        break

                    try:
                        result = await getattr(client, method)(
                            *args, **kwargs
                        )
                        if not response.done():
                            response.set_result(result)
                    except Exception as exc:
                        if not response.done():
                            response.set_exception(exc)

        except BaseException as exc:
            if self._ready is not None and not self._ready.done():
                self._ready.set_exception(exc)

            if self._queue is not None:
                while not self._queue.empty():
                    _, _, _, response = self._queue.get_nowait()
                    if not response.done():
                        response.set_exception(
                            RuntimeError(f"MCP connection stopped: {exc}")
                        )
            raise

        finally:
            self._client = None

    async def _request(self, method, *args, **kwargs):
        if (
            self._task is None
            or self._task.done()
            or self._queue is None
        ):
            raise RuntimeError(
                f"MCP server '{self.config.name}' is not connected"
            )

        response = asyncio.get_running_loop().create_future()
        await self._queue.put((method, args, kwargs, response))
        return await response

    async def disconnect(self):
        if self._task is None:
            return

        task = self._task
        queue = self._queue

        if not task.done() and queue is not None:
            response = asyncio.get_running_loop().create_future()
            await queue.put((None, (), {}, response))
            await response

        await task

        self._client = None
        self._task = None
        self._queue = None
        self._ready = None

    async def list_tools(self):
        discovered = []
        cursor = None

        while True:
            result = await self._request(
                "list_tools",
                cursor=cursor,
            )

            for tool in result.tools:
                discovered.append({
                    "name": tool.name,
                    "description": tool.description or "",
                    "inputSchema": getattr(
                        tool,
                        "input_schema",
                        getattr(tool, "inputSchema", {}),
                    ),
                })

            cursor = getattr(result, "nextCursor", None)
            if cursor is None:
                cursor = getattr(result, "next_cursor", None)

            if not cursor:
                break

        return discovered

    async def call_tool(self, name, arguments):
        return await self._request(
            "call_tool",
            name,
            arguments,
        )
