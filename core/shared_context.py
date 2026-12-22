"""Arani Shared Context — controlled state, snapshots, and execution history."""
from copy import deepcopy
from typing import Any


_RESERVED_KEYS = {
    "execution_results",
    "agent_outputs",
    "context_history",
    "shared_data",
    "step_number",
    "action",
    "capability",
    "expected_outputs",
    "acceptance_criteria",
}


class SharedContext:
    """Manages context shared across sequential agent executions."""

    def __init__(self, initial_context: dict[str, Any] | None = None):
        self._initial = deepcopy(initial_context or {})
        self._shared_data: dict[str, Any] = {}
        self._execution_results: list[dict[str, Any]] = []
        self._agent_outputs: list[dict[str, Any]] = []
        self._history: list[dict[str, Any]] = []

        self._history.append({
            "event": "initialized",
            "sequence": 0,
            "initial_keys": sorted(self._initial.keys()),
        })

    @property
    def initial_context(self) -> dict[str, Any]:
        return deepcopy(self._initial)

    @property
    def execution_results(self) -> list[dict[str, Any]]:
        return deepcopy(self._execution_results)

    @property
    def agent_outputs(self) -> list[dict[str, Any]]:
        return deepcopy(self._agent_outputs)

    @property
    def history(self) -> list[dict[str, Any]]:
        return deepcopy(self._history)

    @property
    def shared_data(self) -> dict[str, Any]:
        return deepcopy(self._shared_data)

    def snapshot(
        self,
        step_number: int | None = None,
        action: str | None = None,
        capability: str | None = None,
        expected_outputs: list[str] | None = None,
        acceptance_criteria: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create an isolated context snapshot for an agent."""
        context = deepcopy(self._initial)

        context["shared_data"] = deepcopy(self._shared_data)
        context["execution_results"] = deepcopy(self._execution_results)
        context["agent_outputs"] = deepcopy(self._agent_outputs)
        context["context_history"] = deepcopy(self._history)

        if step_number is not None:
            context["step_number"] = step_number
        if action is not None:
            context["action"] = action
        if capability is not None:
            context["capability"] = capability
        if expected_outputs:
            context["expected_outputs"] = deepcopy(expected_outputs)
        if acceptance_criteria:
            context["acceptance_criteria"] = deepcopy(acceptance_criteria)

        return context

    def merge_shared_data(
        self,
        updates: dict[str, Any],
        source: str,
        step_number: int | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Merge values into shared_data, protecting existing keys by default."""
        if not isinstance(updates, dict):
            raise TypeError("updates must be a dictionary")

        accepted = []
        conflicts = []

        for key, value in updates.items():
            if not isinstance(key, str) or not key:
                raise ValueError("shared data keys must be non-empty strings")
            if key in _RESERVED_KEYS:
                raise ValueError(f"Reserved context key: {key}")

            if key in self._shared_data and not overwrite:
                conflicts.append(key)
                continue

            self._shared_data[key] = deepcopy(value)
            accepted.append(key)

        if accepted:
            self._history.append({
                "event": "shared_data_merged",
                "sequence": len(self._history),
                "source": source,
                "step_number": step_number,
                "keys": sorted(accepted),
            })

        return {"merged": accepted, "conflicts": conflicts}

    def record_execution(self, record: dict[str, Any]) -> None:
        """Record execution and preserve agent output with provenance."""
        safe_record = deepcopy(record)
        self._execution_results.append(safe_record)

        self._agent_outputs.append({
            "step_number": safe_record.get("step_number"),
            "agent_name": safe_record.get("agent_name"),
            "status": safe_record.get("status"),
            "output": deepcopy(safe_record.get("output")),
            "error": safe_record.get("error"),
        })

        self._history.append({
            "event": "agent_execution_recorded",
            "sequence": len(self._history),
            "step_number": safe_record.get("step_number"),
            "agent_name": safe_record.get("agent_name"),
            "status": safe_record.get("status"),
        })

    def export(self) -> dict[str, Any]:
        """Return a complete defensive copy of the context state."""
        return {
            "initial_context": deepcopy(self._initial),
            "shared_data": deepcopy(self._shared_data),
            "execution_results": deepcopy(self._execution_results),
            "agent_outputs": deepcopy(self._agent_outputs),
            "context_history": deepcopy(self._history),
        }
