"""Adapter connecting scheduled jobs to Arani's agent execution pipeline."""

from core.agent_dispatcher import AgentDispatcher
from core.agent_registry import AgentRegistry
from core.task_delegator import ACTION_CAPABILITY_MAP, TaskAssignment


class ScheduledTaskAdapter:
    """Execute scheduled jobs through Arani's existing agent dispatcher."""

    def __init__(self, registry: AgentRegistry, max_retries: int = 1):
        self.registry = registry
        self.dispatcher = AgentDispatcher(
            registry,
            max_retries=max_retries,
            enable_fallback=True,
        )

    def __call__(self, job):
        metadata = job.metadata

        if not isinstance(metadata, dict):
            raise ValueError("Scheduled job metadata must be a dictionary")

        if metadata.get("execution_mode") == "mechanical":
            return self._run_mechanical(job, metadata)

        action = metadata.get("action")
        if not isinstance(action, str) or not action.strip():
            raise ValueError("Scheduled job metadata must include an action")

        action = action.strip().lower()
        capability = ACTION_CAPABILITY_MAP.get(action)

        if capability is None:
            raise ValueError(f"Unsupported action: {action}")

        preferred_agent = metadata.get("agent_name")

        if preferred_agent is not None:
            if not isinstance(preferred_agent, str) or not preferred_agent.strip():
                raise ValueError("agent_name must be a non-empty string")

            agent = self.registry.get(preferred_agent)
            if capability not in agent.capabilities:
                raise PermissionError(
                    f"Agent '{agent.name}' does not have capability '{capability}'"
                )
        else:
            candidates = self.registry.get_by_capability(capability)
            if not candidates:
                raise RuntimeError(
                    f"No available agent has capability: {capability}"
                )
            agent = candidates[0]

        assignment = TaskAssignment(
            step_number=1,
            description=job.task,
            action=action,
            agent_name=agent.name,
            capability=capability,
        )

        result = self.dispatcher.dispatch(
            [assignment],
            context={
                "scheduled_job_id": job.job_id,
                "scheduled_job_name": job.name,
                **metadata.get("context", {}),
            },
        )

        if not result.is_successful:
            record = result.failed[0]
            raise RuntimeError(record.error or "Scheduled task execution failed")

        return result.succeeded[0].output

    @staticmethod
    def _run_mechanical(job, metadata: dict) -> dict:
        """Execute deterministic zero-LLM scheduled checks cleanly inside Arani workspace."""
        from pathlib import Path
        from tools.filesystem import AraniFilesystem
        from tools.codebase import CodebaseScanner
        from tools.project_runner import WorkspaceProjectRunner
        import yaml

        root = Path(__file__).resolve().parents[2]
        cfg = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8")) or {}
        ws_root = cfg.get("workspace", {}).get("root", str(root / "workspace" / "projects"))
        fs = AraniFilesystem(ws_root)
        check_kind = str(metadata.get("mechanical_kind") or "snapshot").strip().lower()
        target = str(metadata.get("target") or "").strip()

        if check_kind == "crawl":
            from tools.crawler import crawl
            options = metadata["crawl"]
            result = crawl(root, cfg, options["url"], limit=options["limit"],
                           dynamic=options["dynamic"], refresh=True)
            if result["failed"]:
                raise RuntimeError(result["errors"][0])
            return result

        if check_kind in {"monitor", "conditional_scan", "retry_scan"}:
            from tools.workspace_workflows import execute_check
            return execute_check(fs, metadata)

        if check_kind == "syntax_check":
            return {"mode": "mechanical", "kind": "syntax_check", **WorkspaceProjectRunner(fs).check_python_syntax(target)}
        if check_kind == "snapshot":
            return {"mode": "mechanical", "kind": "snapshot", **CodebaseScanner(fs).project_health_snapshot(target)}
        raise ValueError(f"Unsupported mechanical check kind: {check_kind}")
