import asyncio
from mcp.server.mcpserver import MCPServer

server = MCPServer(name="arani-local-test", version="1.0.0")

def greet(name: str) -> str:
    """Return a greeting for the supplied name."""
    return f"Hello {name}! Arani MCP connection is working."

server.add_tool(greet, name="greet", description="Generate a greeting.")

if __name__ == "__main__":
    asyncio.run(server.run_stdio_async())
