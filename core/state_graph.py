"""Lightweight cyclic workflow state graph for Arani (with optional LangGraph bridge)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

START = "__start__"
END = "__end__"


@dataclass
class CompiledAraniGraph:
    """Executable cyclic node graph tracking full step trace cleanly."""

    nodes: dict[str, Callable[[dict[str, Any]], dict[str, Any]]]
    edges: dict[str, str]
    conditionals: dict[str, tuple[Callable[[dict[str, Any]], str], dict[str, str]]]
    max_hops: int = 24

    def invoke(self, initial_state: dict[str, Any]) -> dict[str, Any]:
        state = dict(initial_state or {})
        trace: list[str] = list(state.get("_graph_trace", []))
        current = self.edges.get(START)
        if not current:
            raise ValueError("Graph must define an entry edge from START.")

        hops = 0
        while current and current != END:
            hops += 1
            if hops > self.max_hops:
                raise RuntimeError(f"AraniStateGraph exceeded max_hops ({self.max_hops}) without reaching END.")
            if current not in self.nodes:
                raise KeyError(f"Unknown graph node: {current}")
            trace.append(current)
            update = self.nodes[current](state) or {}
            if isinstance(update, dict):
                state.update(update)

            if current in self.conditionals:
                router_fn, mapping = self.conditionals[current]
                branch = router_fn(state)
                current = mapping.get(branch, branch)
            else:
                current = self.edges.get(current, END)

        state["_graph_trace"] = trace
        return state


class AraniStateGraph:
    """Minimal pure-Python cyclic state graph modeled after LangGraph semantics."""

    def __init__(self):
        self._nodes: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
        self._edges: dict[str, str] = {}
        self._conditionals: dict[str, tuple[Callable[[dict[str, Any]], str], dict[str, str]]] = {}

    def add_node(self, name: str, fn: Callable[[dict[str, Any]], dict[str, Any]]) -> "AraniStateGraph":
        self._nodes[name] = fn
        return self

    def add_edge(self, source: str, target: str) -> "AraniStateGraph":
        self._edges[source] = target
        return self

    def add_conditional_edges(
        self,
        source: str,
        router_fn: Callable[[dict[str, Any]], str],
        mapping: dict[str, str] | None = None,
    ) -> "AraniStateGraph":
        self._conditionals[source] = (router_fn, dict(mapping or {}))
        return self

    def compile(self, max_hops: int = 24, use_langgraph: bool = False):
        if use_langgraph and self.langgraph_available():
            from langgraph.graph import END as LG_END, START as LG_START, StateGraph as LGStateGraph

            graph = LGStateGraph(dict)
            for name, fn in self._nodes.items():
                graph.add_node(name, fn)
            for src, tgt in self._edges.items():
                lg_src = LG_START if src == START else src
                lg_tgt = LG_END if tgt == END else tgt
                graph.add_edge(lg_src, lg_tgt)
            for src, (router_fn, mapping) in self._conditionals.items():
                lg_map = {k: (LG_END if v == END else v) for k, v in mapping.items()}
                graph.add_conditional_edges(src, router_fn, lg_map)
            return graph.compile()
        return CompiledAraniGraph(
            nodes=dict(self._nodes),
            edges=dict(self._edges),
            conditionals=dict(self._conditionals),
            max_hops=max_hops,
        )

    @staticmethod
    def langgraph_available() -> bool:
        import importlib.util
        return importlib.util.find_spec("langgraph") is not None
