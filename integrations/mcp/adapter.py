"""Bridge discovered MCP tools into Arani's existing ToolRegistry."""

import json

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError


class MCPToolAdapter:
    def __init__(self, manager, approval_callback=None):
        self.manager = manager
        self.approval_callback = approval_callback

    def _is_trusted_read_only(self, server_name, tool_name):
        configs = getattr(self.manager, "configs", {})
        config = configs.get(server_name)
        return (
            config is not None
            and tool_name in config.trusted_read_only_tools
            and tool_name in config.allowed_tools
        )

    def _request_approval(self, server_name, tool_name, arguments):
        if self.approval_callback is None:
            return False

        try:
            return self.approval_callback(
                server_name, tool_name, arguments
            ) is True
        except Exception:
            return False

    @staticmethod
    def _validate_arguments(server_name, tool_name, schema, arguments):
        if schema is None:
            if arguments:
                raise ValueError(
                    f"MCP tool '{server_name}__{tool_name}' "
                    "does not declare an input schema; arguments are not permitted"
                )
            return

        if not isinstance(schema, dict):
            raise ValueError(
                f"MCP tool '{server_name}__{tool_name}' has an invalid input schema"
            )

        try:
            Draft202012Validator.check_schema(schema)
        except SchemaError as exc:
            raise ValueError(
                f"MCP tool '{server_name}__{tool_name}' has an invalid JSON Schema: "
                f"{exc.message}"
            ) from exc

        validator = Draft202012Validator(schema)
        errors = list(validator.iter_errors(arguments))
        if errors:
            error = errors[0]
            location = ".".join(str(part) for part in error.absolute_path)
            field = f" at '{location}'" if location else ""
            raise ValueError(
                f"Invalid arguments for MCP tool "
                f"'{server_name}__{tool_name}'{field}: {error.message}"
            )

    def register_tools(self, registry):
        registered = []

        for server_name, tools in self.manager.discover_tools().items():
            for tool in tools:
                original_name = tool["name"]
                exposed_name = f"{server_name}__{original_name}"

                schema = json.dumps(
                    tool.get("inputSchema", {}),
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                description = tool.get("description") or "MCP external tool"
                description = f"{description}\nInput schema: {schema}"

                input_schema = tool.get("inputSchema")

                def execute(
                    _server=server_name,
                    _tool=original_name,
                    _schema=input_schema,
                    **kwargs,
                ):
                    self._validate_arguments(
                        _server, _tool, _schema, kwargs
                    )

                    if not self._is_trusted_read_only(_server, _tool):
                        if not self._request_approval(
                            _server, _tool, kwargs
                        ):
                            raise PermissionError(
                                f"Execution of MCP tool '{_server}__{_tool}' "
                                "was not approved"
                            )

                    result = self.manager.call_tool(
                        _server, _tool, kwargs
                    )

                    if getattr(result, "is_error", getattr(result, "isError", False)):
                        messages = [
                            getattr(item, "text", str(item))
                            for item in getattr(result, "content", [])
                        ]
                        raise RuntimeError(
                            "\n".join(messages) or "MCP tool execution failed"
                        )

                    structured = getattr(result, "structuredContent", None)
                    if structured is None:
                        structured = getattr(result, "structured_content", None)
                    if structured is not None:
                        return structured

                    content = getattr(result, "content", [])
                    texts = [
                        item.text for item in content
                        if hasattr(item, "text")
                    ]
                    out_text = "\n".join(texts) if texts else str(result)
                    try:
                        from security.prompt_guard import is_safe_untrusted_text
                        if not is_safe_untrusted_text(out_text):
                            return f"[SECURITY WARNING: untrusted MCP output flagged for prompt-injection pattern]\n{out_text}"
                    except Exception:
                        pass
                    return out_text

                registry.register(
                    name=exposed_name,
                    description=description,
                    function=execute,
                )
                registered.append(exposed_name)

        return registered

