"""Base class for specialized Arani agents."""

from abc import ABC, abstractmethod
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.agent_store import AgentDirectoryStore


class BaseAgent(ABC):
    """Base contract implemented by specialized Arani agents."""

    def __init__(
        self,
        name: str,
        description: str,
        capabilities: list[str] | tuple[str, ...],
    ):
        self.name = name
        self.description = description
        self.capabilities = tuple(c.lower().strip() for c in capabilities)
        self._agent_store: AgentDirectoryStore | None = None

    def get_agent_store(self, base_dir: str | Path | None = None) -> "AgentDirectoryStore":
        """Lazily initialize and return this agent's isolated directory store."""
        if self._agent_store is None or base_dir is not None:
            from core.agent_store import AgentDirectoryStore

            store = AgentDirectoryStore(self.name, base_dir=base_dir)
            if self._agent_store is None:
                self._agent_store = store
            return store
        return self._agent_store

    @staticmethod
    def collect_tool_evidence(runner: Any) -> list[dict[str, str]]:
        """Expose bounded runtime tool records for independent orchestration checks."""
        results = getattr(runner, "last_tool_results", [])
        if not isinstance(results, list):
            return []

        evidence = []
        for item in results:
            if not isinstance(item, dict):
                continue
            tool = item.get("tool")
            status = item.get("status")
            if not isinstance(tool, str) or status not in {"success", "failed"}:
                continue

            result = item.get("result")
            if isinstance(result, str):
                result_text = result
            else:
                result_text = json.dumps(result, ensure_ascii=False, default=str)
            if len(result_text) > 4000:
                result_text = result_text[:2500] + "\n[truncated]\n" + result_text[-1000:]

            evidence.append({
                "source": "arani_tool_runtime",
                "tool": tool,
                "status": status,
                "result": result_text,
            })
        return evidence

    @abstractmethod
    def run(self, task: str, context: dict[str, Any] | None = None) -> Any:
        """Execute the assigned task using the supplied context."""
        raise NotImplementedError
