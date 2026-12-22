
"""
Arani Tool Registry
Registers approved tools and controls their execution.
"""

import inspect
from typing import Any, Callable, Protocol


_ARG_ALIASES = {
    "path": "relative_path", "file": "relative_path", "filename": "relative_path",
    "filepath": "relative_path", "file_path": "relative_path",
    "dir": "relative_path", "directory": "relative_path", "folder": "relative_path",
    "source": "source", "src": "source", "dest": "destination", "dst": "destination", "target": "destination",
}


def _normalize_arg_names(arguments: dict[str, Any], signature: inspect.Signature) -> dict[str, Any]:
    import json as _json
    params = signature.parameters
    out: dict[str, Any] = {}
    for k, v in arguments.items():
        target = _ARG_ALIASES.get(k)
        if k not in params and target in params and target not in arguments:
            k = target
        p = params.get(k)
        if p is not None and isinstance(v, str):
            ann = p.annotation
            try:
                if ann in (int, "int"):
                    v = int(v)
                elif ann in (float, "float"):
                    v = float(v)
                elif ann in (bool, "bool"):
                    v = v.strip().lower() in ("true", "1", "yes")
                elif ann in (dict, list) or (isinstance(ann, str) and ann.startswith(("dict", "list"))):
                    v = _json.loads(v)
            except ValueError:
                pass
        out[k] = v
    return out


class ToolNotFoundError(Exception):
    pass


class ToolArgumentError(TypeError):
    """Raised when an invocation does not match the registered callable contract."""


class CancellationSignal(Protocol):
    def is_set(self) -> bool: ...


_T = {int: "integer", float: "number", bool: "boolean", str: "string", list: "array", dict: "object"}


def _arg_hint(sig: inspect.Signature) -> str:
    parts = []
    for name, p in sig.parameters.items():
        if name == "cancel_event" or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        parts.append(name if p.default is p.empty else f"{name}?")
    return ", ".join(parts)


def _schema(sig: inspect.Signature) -> dict[str, Any]:
    props: dict[str, Any] = {}
    req: list[str] = []
    for n, p in sig.parameters.items():
        if n == "cancel_event" or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        t = _T.get(p.annotation)
        props[n] = {"type": t} if t else {}
        if p.default is p.empty:
            req.append(n)
    return {"type": "object", "properties": props, "required": req}


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, dict[str, Any]] = {}
        self._cancel_event: CancellationSignal | None = None

    def set_cancel_event(self, cancel_event: CancellationSignal | None) -> None:
        """Attach the owning task's cancellation signal to compatible tools."""
        self._cancel_event = cancel_event

    def register(
        self,
        name: str,
        description: str,
        function: Callable,
        group: str | None = None,
    ) -> None:
        if name in self._tools:
            raise ValueError(f"Tool already registered: {name}")
        if not callable(function):
            raise TypeError("Registered tools must be callable.")

        self._tools[name] = {
            "description": description,
            "function": function,
            "signature": inspect.signature(function),
            "group": group,
        }

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def list_tools(
        self,
        groups: set[str] | list[str] | tuple[str, ...] | None = None,
    ) -> list[dict[str, Any]]:
        """Return tool descriptions and parameter schemas without exposing callable internals."""
        group_set = set(groups) if groups is not None else None
        return [
            {
                "name": name,
                "description": details["description"],
                "args": _arg_hint(details["signature"]),
                "parameters": _schema(details["signature"]),
            }
            for name, details in self._tools.items()
            if group_set is None or details.get("group") in group_set
        ]

    def execute(self, name: str, arguments: dict[str, Any]) -> Any:
        """Execute only explicitly registered tools."""
        if name not in self._tools:
            raise ToolNotFoundError(
                f"Tool '{name}' is not registered."
            )

        function = self._tools[name]["function"]

        if not isinstance(arguments, dict):
            raise TypeError("Tool arguments must be a dictionary.")

        signature = self._tools[name]["signature"]
        arguments = _normalize_arg_names(arguments, signature)
        arguments = {
            k: v for k, v in arguments.items()
            if not (
                k in signature.parameters
                and signature.parameters[k].default is not inspect.Parameter.empty
                and not isinstance(signature.parameters[k].default, bool)
                and (v is None or v is False or v == "")
            )
        }
        invocation_arguments = arguments
        if "cancel_event" in signature.parameters:
            if "cancel_event" in arguments:
                raise ToolArgumentError(
                    f"Invalid arguments for tool '{name}': cancel_event is managed by Arani."
                )
            if self._cancel_event is not None:
                invocation_arguments = {
                    **arguments,
                    "cancel_event": self._cancel_event,
                }
        try:
            signature.bind(**invocation_arguments)
        except TypeError as exc:
            raise ToolArgumentError(
                f"Invalid arguments for tool '{name}': {exc}"
            ) from exc

        import time as _time
        t0 = _time.perf_counter()
        try:
            result = function(**invocation_arguments)
        except Exception as exc:
            try:
                from Telemetry import record_event as _tel_record
                _tel_record(
                    "tool_registry",
                    name,
                    status="failed",
                    duration_ms=(_time.perf_counter() - t0) * 1000.0,
                    error=str(exc),
                    detail={"arguments": arguments},
                )
            except Exception:
                pass
            raise
        try:
            from Telemetry import record_event as _tel_record
            bad = isinstance(result, dict) and (result.get("ok") is False or result.get("success") is False)
            _tel_record(
                "tool_registry",
                name,
                status="failed" if bad else "ok",
                duration_ms=(_time.perf_counter() - t0) * 1000.0,
                error=str(result.get("error") or "") if bad else "",
            )
        except Exception:
            pass
        return result
    