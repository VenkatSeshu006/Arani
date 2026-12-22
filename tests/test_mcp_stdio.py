import sys
from pathlib import Path

from integrations.mcp import MCPManager, MCPServerConfig, MCPToolAdapter
from tools.registry import ToolRegistry


def main():
    project_root = Path(__file__).resolve().parents[1]

    config = MCPServerConfig(
        name="local_test",
        command=sys.executable,
        args=["-u", str(project_root / "tests" / "mcp_echo_server.py")],
        cwd=str(project_root),
        allowed_tools=["greet"],
        trusted_read_only_tools=["greet"],
    )

    manager = MCPManager([config], operation_timeout=30)

    try:
        print("1. Starting MCP server...")
        statuses = manager.start()
        print(statuses)

        assert statuses["local_test"]["connected"], "MCP server failed to connect"

        print("\n2. Discovering permitted tools...")
        tools = manager.discover_tools()
        print(tools)

        assert any(
            tool["name"] == "greet"
            for tool in tools["local_test"]
        ), "greet tool was not discovered"

        print("\n3. Registering tools in Arani ToolRegistry...")
        registry = ToolRegistry()
        approval_requests = []

        def approval_callback(server, tool, arguments):
            approval_requests.append((server, tool, arguments))
            return True

        adapter = MCPToolAdapter(
            manager,
            approval_callback=approval_callback,
        )

        registered = adapter.register_tools(registry)
        print("Registered:", registered)

        assert registered == ["local_test__greet"]

        print("\n4. Executing trusted read-only tool...")
        result = registry.execute(
            "local_test__greet",
            {"name": "Arani"},
        )
        print("Result:", result)

        assert "Hello Arani" in str(result)
        assert approval_requests == [], "Trusted tool unexpectedly requested approval"

        print("\n5. Testing approval-required execution...")
        manager.configs["local_test"].trusted_read_only_tools = []

        approval_registry = ToolRegistry()
        MCPToolAdapter(
            manager,
            approval_callback=approval_callback,
        ).register_tools(approval_registry)

        approved_result = approval_registry.execute(
            "local_test__greet",
            {"name": "Arani Approval"},
        )

        print("Approved result:", approved_result)

        assert "Hello Arani Approval" in str(approved_result)
        assert len(approval_requests) == 1

        print("Approval callback:", approval_requests)
        print("\nMCP END-TO-END ACCEPTANCE: PASSED")

    finally:
        print("\n6. Stopping MCP server...")
        manager.stop()
        print("MCP manager stopped.")


if __name__ == "__main__":
    main()
