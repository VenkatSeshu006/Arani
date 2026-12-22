"""Arani Agent Dispatcher — execution, bounded retries, and fallback recovery."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import threading
from typing import Any


from core.agent_registry import AgentRegistry
from core.budget import Budget
from core.task_delegator import TaskAssignment
from core.shared_context import SharedContext
from core.trace import get_active_recorder


@dataclass
class ExecutionRecord:
    step_number: int
    agent_name: str
    task: str
    status: str
    output: Any = None
    error: str | None = None
    recovery: dict[str, Any] = field(default_factory=dict)


@dataclass
class DispatchResult:
    records: list[ExecutionRecord] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=dict)

    @property
    def succeeded(self) -> list[ExecutionRecord]:
        return [record for record in self.records if record.status == "completed"]

    @property
    def failed(self) -> list[ExecutionRecord]:
        return [record for record in self.records if record.status == "failed"]

    @property
    def is_successful(self) -> bool:
        return not self.failed and bool(self.records)


class AgentDispatcher:
    """Executes assignments with bounded retry and capability fallback."""

    PERMANENT_EXCEPTIONS = (ValueError, TypeError, PermissionError, InterruptedError)

    @staticmethod
    def _worker_limit(requested):
        """Conserve Windows memory during parallel specialist work."""
        from core.budget import free_memory_gib
        limit = max(1, min(requested, 4))
        available = free_memory_gib() if limit > 1 else None
        if available is not None:
            limit = min(limit, 1 if available < 1 else 2 if available < 2 else 4)
        return limit

    def __init__(
        self,
        registry: AgentRegistry,
        max_retries: int = 1,
        enable_fallback: bool = True,
        middleware=None,
    ):
        if not isinstance(max_retries, int) or max_retries < 0:
            raise ValueError("max_retries must be a non-negative integer")

        self.registry = registry
        self.max_retries = max_retries
        self.enable_fallback = enable_fallback
        if middleware is None:
            from core.governance_middleware import GovernanceMiddleware
            middleware = GovernanceMiddleware()
        self.middleware = middleware

    def _execute_once(self, agent, assignment, shared_context):
        if agent.status != "available":
            raise RuntimeError(f"Agent is not available: {agent.name} ({agent.status})")

        if agent.handler is None:
            raise RuntimeError(f"Agent has no registered handler: {agent.name}")

        required_capability = assignment.capability.strip().lower()

        if required_capability not in agent.capabilities:
            raise RuntimeError(
                f"Agent '{agent.name}' is not authorized for capability "
                f"'{required_capability}'. Declared capabilities: "
                f"{list(agent.capabilities)}"
            )

        task_context = shared_context.snapshot(
            step_number=assignment.step_number,
            action=assignment.action,
            capability=assignment.capability,
            expected_outputs=assignment.expected_outputs,
            acceptance_criteria=assignment.acceptance_criteria,
        )
        budget = Budget.from_context(task_context)
        decision = self.middleware.pre_dispatch(agent.name, assignment.description, task_context, budget=budget)
        if not decision.allowed:
            raise PermissionError(decision.reason)

        rec = get_active_recorder()
        tid = str(task_context.get("task_id") or "") or None
        rec.start(agent.name, parent="orchestrator", task_id=tid)
        try:
            result = agent.handler(assignment.description, task_context)
        except Exception:
            rec.end("failed")
            raise
        status = result.get("status", "completed") if isinstance(result, dict) else "completed"
        rec.end(str(status))
        return result
    
    def _fallback_candidates(self, assignment, excluded_names):
        try:
            candidates = self.registry.get_by_capability(assignment.capability)
        except Exception:
            return []

        return [
            agent for agent in candidates
            if agent.name.lower() not in excluded_names
            and agent.status == "available"
            and agent.handler is not None
        ]

    def _execute_assignment(self, assignment, shared_context):
        attempts = 0
        attempted_agents = []
        recovery_actions = []
        excluded_names = set()

        try:
            primary = self.registry.get(assignment.agent_name)
        except Exception as exc:
            return None, {
                "attempts": 0,
                "attempted_agents": [],
                "recovered": False,
                "recovery_actions": [],
                "final_error": f"{type(exc).__name__}: {exc}",
            }

        excluded_names.add(primary.name.lower())
        last_error = None
        last_exception_permanent = False

        # Primary agent with bounded retries.
        for attempt_index in range(self.max_retries + 1):
            attempts += 1
            attempted_agents.append(primary.name)

            try:
                output = self._execute_once(primary, assignment, shared_context)
                if attempt_index > 0:
                    recovery_actions.append({
                        "action": "retry",
                        "agent": primary.name,
                        "attempt": attempt_index + 1,
                        "result": "success",
                    })

                return output, {
                    "attempts": attempts,
                    "attempted_agents": attempted_agents,
                    "recovered": bool(recovery_actions),
                    "recovery_actions": recovery_actions,
                    "final_error": None,
                }

            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"

                permanent = isinstance(exc, self.PERMANENT_EXCEPTIONS)
                last_exception_permanent = permanent

                recovery_actions.append({
                    "action": "attempt",
                    "agent": primary.name,
                    "attempt": attempt_index + 1,
                    "result": "failed",
                    "error": last_error,
                    "retryable": not permanent,
                })

                if permanent:
                    break

        # Fallback only after retry exhaustion for retryable failures.
        if self.enable_fallback and last_error and not last_exception_permanent:
            candidates = self._fallback_candidates(assignment, excluded_names)

            for fallback_agent in candidates:
                attempts += 1
                attempted_agents.append(fallback_agent.name)
                excluded_names.add(fallback_agent.name.lower())

                recovery_actions.append({
                    "action": "fallback",
                    "from_agent": primary.name,
                    "to_agent": fallback_agent.name,
                    "result": "attempting",
                })

                try:
                    output = self._execute_once(
                        fallback_agent, assignment, shared_context
                    )

                    recovery_actions[-1]["result"] = "success"

                    return output, {
                        "attempts": attempts,
                        "attempted_agents": attempted_agents,
                        "recovered": True,
                        "recovery_actions": recovery_actions,
                        "final_error": None,
                    }

                except Exception as exc:
                    fallback_error = f"{type(exc).__name__}: {exc}"
                    last_error = fallback_error
                    recovery_actions[-1]["result"] = "failed"
                    recovery_actions[-1]["error"] = fallback_error
                    if isinstance(exc, self.PERMANENT_EXCEPTIONS):
                        break

        return None, {
            "attempts": attempts,
            "attempted_agents": attempted_agents,
            "recovered": False,
            "recovery_actions": recovery_actions,
            "final_error": last_error or "Execution failed",
        }

    @staticmethod
    def _validate_output_schema(assignment: TaskAssignment, output: Any) -> str | None:
        """Validate agent output against assignment.output_schema; return error message or None."""
        schema = getattr(assignment, "output_schema", None)
        if isinstance(schema, dict) and schema:
            if not isinstance(output, dict) or any(k not in output for k in schema):
                missing = [k for k in schema if not isinstance(output, dict) or k not in output]
                return f"Schema validation failed; missing keys: {missing}"
        return None

    def _build_execution_record(
        self,
        assignment: TaskAssignment,
        output: Any,
        recovery: dict[str, Any],
    ) -> ExecutionRecord:
        """Construct an ExecutionRecord from execution output, applying output_schema validation."""
        if recovery["final_error"] is None:
            schema_error = self._validate_output_schema(assignment, output)
            if isinstance(output, dict):
                status = output.get("status")
                if status and status not in {"completed", "passed", "success"}:
                    schema_error = f"Specialist returned {status}"
            from core.verification import result_problem
            schema_error = schema_error or result_problem(output)
            if schema_error is not None:
                return ExecutionRecord(
                    step_number=assignment.step_number,
                    agent_name=recovery["attempted_agents"][-1],
                    task=assignment.description,
                    status="failed",
                    output=output,
                    error=schema_error,
                    recovery=recovery,
                )
            return ExecutionRecord(
                step_number=assignment.step_number,
                agent_name=recovery["attempted_agents"][-1],
                task=assignment.description,
                status="completed",
                output=output,
                recovery=recovery,
            )
        return ExecutionRecord(
            step_number=assignment.step_number,
            agent_name=assignment.agent_name,
            task=assignment.description,
            status="failed",
            error=recovery["final_error"],
            recovery=recovery,
        )

    def _run_single_capture(self, assignment, shared_context) -> "ExecutionRecord":
        """Execute one assignment with the existing retry/fallback logic, return record (thread-safe)."""
        output, recovery = self._execute_assignment(assignment, shared_context or SharedContext())
        return self._build_execution_record(assignment, output, recovery)

    def _run_single(self, assignment, result: "DispatchResult", shared_context) -> None:
        """Execute one assignment, append record to result."""
        rec = self._run_single_capture(assignment, shared_context)
        result.records.append(rec)

    def dispatch_dag(
        self,
        assignments: list[TaskAssignment],
        shared_context: "SharedContext | None" = None,
        *, progress_callback=None, max_workers=4,
    ) -> "DispatchResult":
        """Execute assignments in dependency-graph order; ready steps run immediately in parallel."""
        from concurrent.futures import FIRST_COMPLETED, wait

        if not assignments:
            return DispatchResult()

        shared_context = shared_context or SharedContext()
        step_map = {a.step_number: a for a in assignments}
        dep_map: dict[int, set[int]] = {
            a.step_number: set(getattr(a, "depends_on", [])) for a in assignments
        }

        from copy import deepcopy
        from graphlib import TopologicalSorter

        if len(step_map) != len(assignments) or any(not deps <= step_map.keys() for deps in dep_map.values()):
            raise ValueError("Duplicate step number or unknown prerequisite")
        TopologicalSorter(dep_map).prepare()  # Reject cycles before any tool can run.
        result = DispatchResult()
        failed_steps = set()
        completed_steps: set[int] = set()
        in_flight: dict[Any, int] = {}
        context_lock = threading.Lock()

        def notify(kind, step, status):
            if progress_callback:
                try:
                    progress_callback({"type": kind, "step_number": step.step_number,
                                       "agent_name": step.agent_name, "task": step.description, "status": status})
                except Exception:
                    pass

        def _record(rec: ExecutionRecord) -> None:
            notify("agent_finished", step_map[rec.step_number], rec.status)
            if isinstance(rec.output, dict):
                if "context" in rec.output:
                    rec.output = {k: v for k, v in rec.output.items() if k != "context"}
            if rec.status != "completed":
                failed_steps.add(rec.step_number)
            result.records.append(rec)
            completed_steps.add(rec.step_number)
            with context_lock:
                shared_context.record_execution({
                    "step_number": rec.step_number,
                    "agent_name": rec.agent_name,
                    "action": step_map[rec.step_number].action,
                    "expected_outputs": step_map[rec.step_number].expected_outputs,
                    "task": rec.task,
                    "status": rec.status,
                    "output": rec.output,
                    "error": rec.error,
                    "recovery": rec.recovery,
                })

        with ThreadPoolExecutor(max_workers=self._worker_limit(min(max_workers, len(assignments))), thread_name_prefix="arani-dag") as pool:
            while len(completed_steps) < len(assignments):
                ready = [
                    step_map[sn]
                    for sn in dep_map
                    if sn not in completed_steps
                    and sn not in in_flight.values()
                    and dep_map[sn].issubset(completed_steps)
                ]
                blocked = [a for a in ready if dep_map[a.step_number] & failed_steps]
                for a in blocked:
                    _record(ExecutionRecord(a.step_number, a.agent_name, a.description, "failed",
                                            error="Prerequisite failed. Step skipped."))
                if blocked:
                    continue

                if len(ready) == 1 and not in_flight:
                    notify("agent_started", ready[0], "running")
                    _record(self._run_single_capture(ready[0], shared_context))
                    continue

                for assignment in ready:
                    notify("agent_started", assignment, "running")
                    with context_lock:
                        local_snapshot = deepcopy(shared_context)
                    fut = pool.submit(self._run_single_capture, assignment, local_snapshot)
                    in_flight[fut] = assignment.step_number

                if in_flight:
                    done, _ = wait(in_flight.keys(), return_when=FIRST_COMPLETED)
                    for fut in done:
                        in_flight.pop(fut, None)
                        _record(fut.result())

        result.context = shared_context.export()
        return result

    def dispatch(
        self,
        assignments: list[TaskAssignment],
        context: dict[str, Any] | None = None,
        progress_callback=None,
        parallel: bool = False,
        max_workers: int = 3,
    ) -> DispatchResult:
        shared_context = SharedContext(context)
        if any(getattr(a, "depends_on", None) for a in assignments):
            return self.dispatch_dag(assignments, shared_context, progress_callback=progress_callback,
                                     max_workers=max_workers if parallel else 1)
        result = DispatchResult()

        if parallel and len(assignments) > 1:
            context_lock = threading.Lock()

            def _run_parallel(assignment: TaskAssignment) -> ExecutionRecord:
                if progress_callback:
                    try:
                        progress_callback({
                            "type": "agent_started",
                            "step_number": assignment.step_number,
                            "agent_name": assignment.agent_name,
                            "task": assignment.description,
                            "status": "running",
                        })
                    except Exception:
                        pass
                with context_lock:
                    local_snapshot = SharedContext(shared_context.export())
                output, recovery = self._execute_assignment(assignment, local_snapshot)
                record = self._build_execution_record(assignment, output, recovery)
                if progress_callback:
                    try:
                        progress_callback({
                            "type": "agent_finished",
                            "step_number": record.step_number,
                            "agent_name": record.agent_name,
                            "task": record.task,
                            "status": record.status,
                            "error": record.error,
                        })
                    except Exception:
                        pass
                return record

            workers = self._worker_limit(min(int(max_workers), len(assignments)))
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="arani-swarm") as pool:
                records = list(pool.map(_run_parallel, assignments))
            for record in records:
                result.records.append(record)
                shared_context.record_execution({
                    "step_number": record.step_number,
                    "agent_name": record.agent_name,
                    "task": record.task,
                    "status": record.status,
                    "output": record.output,
                    "error": record.error,
                    "recovery": record.recovery,
                })
            result.context = shared_context.export()
            return result

        for assignment in assignments:
            if progress_callback:
                try:
                    progress_callback({
                        "type": "agent_started",
                        "step_number": assignment.step_number,
                        "agent_name": assignment.agent_name,
                        "task": assignment.description,
                        "status": "running",
                    })
                except Exception:
                    pass
            output, recovery = self._execute_assignment(
                assignment, shared_context
            )

            record = self._build_execution_record(assignment, output, recovery)

            result.records.append(record)

            if progress_callback:
                try:
                    progress_callback({
                        "type": "agent_finished",
                        "step_number": record.step_number,
                        "agent_name": record.agent_name,
                        "task": record.task,
                        "status": record.status,
                        "error": record.error,
                    })
                except Exception:
                    pass

            shared_context.record_execution({
                "step_number": record.step_number,
                "agent_name": record.agent_name,
                "task": record.task,
                "status": record.status,
                "output": record.output,
                "error": record.error,
                "recovery": record.recovery,
            })

        result.context = shared_context.export()
        return result
