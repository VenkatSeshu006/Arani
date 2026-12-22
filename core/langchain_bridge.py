"""LangChain-Core bridge for AraniLLM and ToolRegistry."""

from __future__ import annotations

import json
from typing import Any, Iterator

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, create_model

from tools.registry import ToolRegistry


def _messages_to_arani(messages: list[BaseMessage]) -> tuple[str, list[dict[str, str]]]:
    system_parts: list[str] = []
    chat_messages: list[dict[str, str]] = []
    for msg in messages:
        content = msg.content if isinstance(msg.content, str) else json.dumps(msg.content)
        if isinstance(msg, SystemMessage):
            system_parts.append(content)
        elif isinstance(msg, HumanMessage):
            chat_messages.append({"role": "user", "content": content})
        elif isinstance(msg, AIMessage):
            chat_messages.append({"role": "assistant", "content": content})
        elif isinstance(msg, ToolMessage):
            chat_messages.append({"role": "user", "content": f"[Tool {msg.name or 'output'}]: {content}"})
        else:
            chat_messages.append({"role": "user", "content": content})
    system_prompt = "\n".join(system_parts) or "You are Arani, a local AI coding agent."
    return system_prompt, chat_messages


class AraniChatModel(BaseChatModel):
    """LangChain BaseChatModel adapter backed by any AraniLLM-compatible client."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    llm: Any
    temperature: float = 0.2
    max_tokens: int = 1024
    bound_tools: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "arani-local-chat"

    def bind_tools(self, tools: list[Any], **kwargs: Any) -> "AraniChatModel":
        formatted: list[dict[str, Any]] = []
        for tool in tools:
            if isinstance(tool, dict):
                formatted.append(tool)
            elif hasattr(tool, "name") and hasattr(tool, "description"):
                schema = tool.args_schema.model_json_schema() if getattr(tool, "args_schema", None) else {
                    "type": "object",
                    "additionalProperties": True,
                }
                formatted.append({
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": schema,
                })
        return AraniChatModel(
            llm=self.llm,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            bound_tools=formatted,
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        system_prompt, payload = _messages_to_arani(messages)
        text = self.llm.chat(
            messages=payload,
            system_prompt=system_prompt,
            tools=self.bound_tools or None,
            temperature=kwargs.get("temperature", self.temperature),
            max_tokens=kwargs.get("max_tokens", self.max_tokens),
        )
        tool_calls = []
        if isinstance(text, str) and text.startswith("{"):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and "action" in parsed and "arguments" in parsed:
                    tool_calls = [{
                        "name": str(parsed["action"]),
                        "args": parsed["arguments"] if isinstance(parsed["arguments"], dict) else {},
                        "id": f"call_{parsed['action']}",
                        "type": "tool_call",
                    }]
            except json.JSONDecodeError:
                pass
        ai_msg = AIMessage(content="" if tool_calls else str(text), tool_calls=tool_calls)
        return ChatResult(generations=[ChatGeneration(message=ai_msg)])


_PY_TYPES = {
    "integer": int,
    "number": float,
    "boolean": bool,
    "string": str,
    "array": list,
    "object": dict,
}


def registry_to_langchain_tools(
    registry: ToolRegistry,
    groups: set[str] | list[str] | tuple[str, ...] | None = None,
) -> list[StructuredTool]:
    """Convert Arani ToolRegistry entries into LangChain StructuredTool instances."""
    lc_tools: list[StructuredTool] = []
    for entry in registry.list_tools(groups=groups):
        name = entry["name"]
        params = entry.get("parameters") or {}
        props = params.get("properties") or {}
        required = set(params.get("required") or [])

        fields: dict[str, tuple[Any, Any]] = {}
        for arg_name, spec in props.items():
            py_type = _PY_TYPES.get(spec.get("type", ""), Any)
            default = ... if arg_name in required else None
            fields[arg_name] = (py_type if arg_name in required else (py_type | None), default)

        args_model: type[BaseModel] = create_model(f"{name}_Args", **fields) if fields else create_model(f"{name}_Args")

        def _invoke(_tool_name: str = name, **kwargs: Any) -> Any:
            clean = {k: v for k, v in kwargs.items() if v is not None}
            return registry.execute(_tool_name, clean)

        lc_tools.append(
            StructuredTool.from_function(
                func=_invoke,
                name=name,
                description=entry.get("description", name),
                args_schema=args_model,
            )
        )
    return lc_tools
