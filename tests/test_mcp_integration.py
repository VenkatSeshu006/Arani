import asyncio

import pytest

from integrations.mcp import MCPManager, MCPServerConfig, MCPToolAdapter
from tools.registry import ToolRegistry


class FakeMCPManager:
    def __init__(self):
        self.calls = []

    def discover_tools(self):
        return {
            "local_test": [
                {
                    "name": "hello",
                    "description": "Returns a greeting",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"}
                        },
                        "required": ["name"],
                        "additionalProperties": False,
                    },
                }
            ]
        }

    def call_tool(self, server, tool, arguments):
        self.calls.append((server, tool, arguments))
        return type(
            "Result",
            (),
            {
                "isError": False,
                "structuredContent": {"message": f"Hello {arguments['name']}"},
                "content": [],
            },
        )()


def test_mcp_server_config():
    config = MCPServerConfig(
        name="local_test",
        command="python",
        args=["server.py"],
    )
    assert config.enabled is True
    assert config.allowed_tools == []


def test_invalid_server_name():
    with pytest.raises(ValueError):
        MCPServerConfig(name="bad name", command="python")


def test_invalid_server_command():
    with pytest.raises(ValueError):
        MCPServerConfig(name="valid", command="")


def test_mcp_tool_registration_and_execution():
    manager = FakeMCPManager()
    registry = ToolRegistry()

    registered = MCPToolAdapter(
        manager, approval_callback=lambda *_: True
    ).register_tools(registry)

    assert registered == ["local_test__hello"]
    result = registry.execute(
        "local_test__hello",
        {"name": "Arani"},
    )

    assert result == {"message": "Hello Arani"}
    assert manager.calls == [
        ("local_test", "hello", {"name": "Arani"})
    ]


def test_mcp_tool_error_propagation():
    class ErrorManager(FakeMCPManager):
        def call_tool(self, server, tool, arguments):
            return type(
                "Result",
                (),
                {
                    "isError": True,
                    "content": [
                        type("Text", (), {"text": "External tool failed"})()
                    ],
                },
            )()

    registry = ToolRegistry()
    MCPToolAdapter(
        ErrorManager(), approval_callback=lambda *_: True
    ).register_tools(registry)

    with pytest.raises(RuntimeError, match="External tool failed"):
        registry.execute("local_test__hello", {"name": "Arani"})


def test_mcp_tool_rejects_missing_required_argument():
    manager = FakeMCPManager()
    registry = ToolRegistry()
    MCPToolAdapter(manager).register_tools(registry)

    with pytest.raises(ValueError, match="name"):
        registry.execute("local_test__hello", {})

    assert manager.calls == []


def test_mcp_tool_rejects_unexpected_argument():
    manager = FakeMCPManager()
    registry = ToolRegistry()
    MCPToolAdapter(manager).register_tools(registry)

    with pytest.raises(ValueError, match="unexpected"):
        registry.execute(
            "local_test__hello",
            {"name": "Arani", "unexpected": True},
        )

    assert manager.calls == []


def test_mcp_tool_rejects_wrong_argument_type():
    manager = FakeMCPManager()
    registry = ToolRegistry()
    MCPToolAdapter(manager).register_tools(registry)

    with pytest.raises(ValueError, match="not of type"):
        registry.execute("local_test__hello", {"name": 123})

    assert manager.calls == []

class FakeManagerClient:
    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return [
            {
                "name": "hello",
                "description": "Safe greeting",
                "inputSchema": {"type": "object"},
            },
            {
                "name": "delete_everything",
                "description": "Destructive operation",
                "inputSchema": {"type": "object"},
            },
        ]

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return {"executed": name}


def make_test_manager(allowed_tools):
    config = MCPServerConfig(
        name="local_test",
        command="python",
        allowed_tools=allowed_tools,
    )
    manager = MCPManager([config])
    client = FakeManagerClient()
    manager._clients["local_test"] = client
    manager._submit = lambda coroutine: asyncio.run(coroutine)
    return manager, client


def test_manager_empty_allowlist_denies_all_tools():
    manager, client = make_test_manager([])

    assert manager.list_tools("local_test") == []

    with pytest.raises(PermissionError):
        manager.call_tool("local_test", "hello", {})

    assert client.calls == []


def test_manager_allowlist_restricts_discovery_and_execution():
    manager, client = make_test_manager(["hello"])

    tools = manager.list_tools("local_test")
    assert [tool["name"] for tool in tools] == ["hello"]

    with pytest.raises(PermissionError):
        manager.call_tool("local_test", "delete_everything", {})

    assert client.calls == []

    result = manager.call_tool("local_test", "hello", {"name": "Arani"})
    assert result == {"executed": "hello"}
    assert client.calls == [("hello", {"name": "Arani"})]


def test_mcp_tool_denied_without_approval_callback():
    manager = FakeMCPManager()
    registry = ToolRegistry()
    MCPToolAdapter(manager).register_tools(registry)

    with pytest.raises(PermissionError, match="not approved"):
        registry.execute("local_test__hello", {"name": "Arani"})

    assert manager.calls == []


def test_mcp_tool_denied_when_approval_rejected():
    manager = FakeMCPManager()
    registry = ToolRegistry()
    approval_requests = []

    def reject_approval(server, tool, arguments):
        approval_requests.append((server, tool, arguments))
        return False

    MCPToolAdapter(
        manager, approval_callback=reject_approval
    ).register_tools(registry)

    with pytest.raises(PermissionError, match="not approved"):
        registry.execute("local_test__hello", {"name": "Arani"})

    assert approval_requests == [
        ("local_test", "hello", {"name": "Arani"})
    ]
    assert manager.calls == []


def test_trusted_read_only_tool_executes_without_approval():
    manager = FakeMCPManager()
    manager.configs = {
        "local_test": MCPServerConfig(
            name="local_test",
            command="python",
            allowed_tools=["hello"],
            trusted_read_only_tools=["hello"],
        )
    }

    registry = ToolRegistry()

    def unexpected_approval(*args):
        raise AssertionError("Trusted read-only tool requested approval")

    MCPToolAdapter(
        manager, approval_callback=unexpected_approval
    ).register_tools(registry)

    result = registry.execute(
        "local_test__hello", {"name": "Arani"}
    )

    assert result == {"message": "Hello Arani"}
    assert manager.calls == [
        ("local_test", "hello", {"name": "Arani"})
    ]



def test_arani_agent_uses_mcp_result_in_normal_reasoning_loop(monkeypatch):
    import core.agent as agent_module

    manager = FakeMCPManager()
    approval_requests = []
    observed_prompts = []

    class FakeLocalLLM:
        def __init__(self):
            self.responses = iter([
                '{"action":"local_test__hello","arguments":{"name":"Arani"}}',
                '{"action":"finish","answer":"The greeting is Hello Arani."}',
            ])

        def generate(self, prompt, **kwargs):
            observed_prompts.append(prompt)
            response = next(self.responses)
            if len(observed_prompts) == 2:
                assert "Hello Arani" in prompt
            return response

    monkeypatch.setattr(agent_module, "AraniLLM", FakeLocalLLM)
    monkeypatch.setattr(agent_module, "MemoryManager", None)
    monkeypatch.setattr(agent_module, "SkillSelector", None)

    agent = agent_module.AraniAgent(
        mcp_manager=manager,
        mcp_approval_callback=lambda *args: approval_requests.append(args) or True,
    )

    result = agent.run("Use the MCP greeting tool and tell me its result.")

    assert "The greeting is Hello Arani." in result
    assert "Verification: PASSED" in result
    assert manager.calls == [
        ("local_test", "hello", {"name": "Arani"})
    ]
    assert approval_requests == [
        ("local_test", "hello", {"name": "Arani"})
    ]
    assert len(observed_prompts) == 2


def test_cloudflare_documentation_is_lazy_and_network_gated(tmp_path, monkeypatch):
    from tools.arani_tools import build_registry
    from core.mcp_client import RemoteMCPClient
    calls = []
    def call(self, name, args):
        calls.append((self.base_url, self.bearer_token, name, args))
        return [{"type": "text", "text": "Workers"}]
    monkeypatch.setattr(RemoteMCPClient, "call_tool", call)
    name = "search_cloudflare_documentation"
    for network, web in [(False, True), (True, False), (True, True)]:
        registry = build_registry(str(tmp_path), {"security": {"allow_network": network, "web_research_enabled": web}})
        assert (name in {t["name"] for t in registry.list_tools()}) == (network and web)
    assert not calls
    assert registry.execute(name, {"query": "Workers"})["content_is_untrusted"]
    assert calls == [("https://docs.mcp.cloudflare.com/mcp", None, name, {"query": "Workers"})]


def test_remote_discovery_rejects_empty_or_disallowed_tools(monkeypatch):
    import asyncio
    import pytest
    from integrations.mcp.manager import _HTTPMCPClientAdapter
    from integrations.mcp.config import MCPServerConfig
    adapter = _HTTPMCPClientAdapter(MCPServerConfig(name="cloudflare", transport="http",
        url="https://mcp.cloudflare.com/mcp", allowed_tools=["search"]))
    for tools in ([], [{"name": "execute"}]):
        monkeypatch.setattr(adapter._remote, "list_tools", lambda: tools)
        with pytest.raises(RuntimeError, match="No permitted"):
            asyncio.run(adapter.connect())
    monkeypatch.setattr(adapter._remote, "_rpc", lambda *args: {"result": {"isError": True}})
    with pytest.raises(RuntimeError, match="tool failure"):
        adapter._remote.call_tool("search", {})


def test_dispatch_binding_and_approval_snapshot():
    manager = FakeMCPManager()
    registry = ToolRegistry()

    def approve(server, tool, args):
        args["name"] = "changed"
        return True

    MCPToolAdapter(manager, approve).register_tools(registry)
    registry.execute("local_test__hello", {"name": "original"})
    assert manager.calls == [("local_test", "hello", {"name": "original"})]
    with pytest.raises(ValueError):
        registry.execute("local_test__hello", {"name": "test", "_tool": "other"})
    assert len(manager.calls) == 1
