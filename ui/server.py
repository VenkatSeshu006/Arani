from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from core.contracts import TaskArtifact, TaskCheckpoint, TaskEvent, TaskStatus
from core.feature_integration import FeatureIntegrationStore
from core.arani_approval import make_arani_upgrade_approval_callback
from core.llm import AraniLLM
from core.router import AraniRouter
from core.scheduler.models import ScheduledJob
from core.scheduler.store import SchedulerStore
from memory.arani_profile import AraniProfileStore
from memory.knowledge import KnowledgeStore
from tools.arani_tools import build_registry
from ui.session_store import UISessionStore
from ui import telemetry


ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = Path(
    yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")).get("workspace", {}).get(
        "root", ROOT / "workspace" / "projects"
    )
) if (ROOT / "config.yaml").exists() else ROOT / "workspace" / "projects"
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
VALID_TASK_STATUSES = {item.value for item in TaskStatus}
ALLOWED_ORIGINS = {
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:8765",
    "http://localhost:8765",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _local_model_status() -> dict[str, Any]:
    try:
        config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        config = {}
    model_config = config.get("model", {})
    endpoint = model_config.get("base_url", "http://127.0.0.1:64733/v1")
    model = model_config.get("name")
    state = "unavailable"
    available_models: list[str] = []
    try:
        foundry = shutil.which("foundry")
        if foundry:
            result = subprocess.run(
                ["foundry", "server", "status", "--output", "json"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if result.returncode == 0:
                payload = json.loads(result.stdout or "{}")
                if payload:
                    state = "ready" if payload.get("ready") or payload.get("state") == "ready" else "starting"
                    if payload.get("running") is False:
                        state = "unavailable"
                    if state == "ready":
                        for url in payload.get("webUrls", []):
                            try:
                                endpoint = AraniLLM._validate_local_endpoint(url)
                                break
                            except ValueError:
                                continue
                    available_models = payload.get("models") or payload.get("available_models") or []
    except Exception:
        pass
    return {
        "state": state,
        "endpoint": endpoint,
        "model": model,
        "available_models": available_models,
        "network_enabled": bool(config.get("security", {}).get("allow_network", False)),
    }


class ApprovalBroker:
    def __init__(self, store: UISessionStore):
        self.store = store
        self._lock = threading.Lock()
        self._pending: dict[str, dict[str, Any]] = {}
        self._waiters: dict[str, threading.Event] = {}
        self._results: dict[str, bool] = {}

    def request(self, kind: str, details: dict[str, Any]) -> bool:
        approval_id = str(uuid.uuid4())
        self.store.record_approval_request(approval_id, kind, _utc_now())
        with self._lock:
            self._pending[approval_id] = {
                "id": approval_id,
                "kind": kind,
                "details": dict(details),
            }
            event = threading.Event()
            self._waiters[approval_id] = event
        signaled = event.wait(timeout=300)
        with self._lock:
            result = self._results.pop(approval_id, False)
            self._pending.pop(approval_id, None)
            self._waiters.pop(approval_id, None)
        if not signaled:
            self.store.resolve_approval(approval_id, "rejected")
        return result

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._pending.values())

    def resolve(self, approval_id: str, approved: bool) -> bool:
        with self._lock:
            if approval_id not in self._pending:
                return False
            self._results[approval_id] = bool(approved)
            event = self._waiters.get(approval_id)
            self._pending.pop(approval_id, None)
        if event:
            event.set()
        return self.store.resolve_approval(approval_id, "approved" if approved else "rejected")


class Dashboard:
    def __init__(self):
        self.store = UISessionStore(ROOT / "data" / "arani_ui_sessions.db")
        self.tasks: dict[str, dict[str, Any]] = {}
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="arani-ui")
        self._cancel_events: dict[str, threading.Event] = {}
        self._approval_broker = ApprovalBroker(self.store)
        for task in self.store.list_recent(limit=500):
            self.tasks[task["id"]] = task

    def submit(
        self,
        prompt: str,
        mode: str = "agent",
        session_id: str | None = None,
        idempotency_key: str | None = None,
        request_hash: str | None = None,
        conversation_id: str | None = None,
    ) -> str:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt cannot be empty.")
        prompt = prompt.strip()
        mode = mode if mode in {"auto", "chat", "agent"} else "agent"
        if session_id and session_id in self.tasks:
            task = self.tasks[session_id]
            task.update({
                "prompt": prompt,
                "title": prompt,
                "mode": mode,
                "status": "queued",
                "updated_at": _utc_now(),
                "active_agent": None,
                "active_tool": None,
                "context_file": None,
                "plan": None,
                "assignments": [],
                "events": [],
                "messages": [
                    {"id": str(uuid.uuid4()), "role": "user", "content": prompt, "at": _utc_now()},
                    {"id": str(uuid.uuid4()), "role": "assistant", "content": "Started a new task.", "at": _utc_now()},
                ],
                "result": None,
                "error": None,
            })
            task_id = session_id
        else:
            task_id = session_id or str(uuid.uuid4())
            now = _utc_now()
            task = {
                "id": task_id,
                "prompt": prompt,
                "title": prompt,
                "mode": mode,
                "status": "queued",
                "created_at": now,
                "updated_at": now,
                "active_agent": None,
                "context_file": None,
                "plan": None,
                "assignments": [],
                "events": [],
                "messages": [{"id": str(uuid.uuid4()), "role": "user", "content": prompt, "at": now}],
                "result": None,
                "error": None,
            }
            self.tasks[task_id] = task
        task["conversation_id"] = conversation_id
        task["conversational"] = False
        self.store.save(task)
        self._cancel_events[task_id] = threading.Event()
        self.pool.submit(self.run_task, task_id, prompt, mode, None)
        return task_id

    def submit_idempotent(
        self,
        prompt: str,
        mode: str = "agent",
        idempotency_key: str | None = None,
        request_hash: str | None = None,
        conversation_id: str | None = None,
    ) -> tuple[str, bool]:
        if not idempotency_key:
            task_id = self.submit(prompt, mode, conversation_id=conversation_id)
            return task_id, True
        existing = self.store.get_idempotency(idempotency_key)
        if existing:
            if existing["request_hash"] != request_hash:
                raise ValueError("Idempotency-Key reused with a different request.")
            return existing["task_id"], False
        task_id = self.submit(prompt, mode, conversation_id=conversation_id)
        self.store.save_idempotency(idempotency_key, request_hash or "", task_id)
        return task_id, True

    def emit(self, task_id: str, event: dict[str, Any]) -> dict[str, Any]:
        task = self.tasks.get(task_id)
        if not task:
            return {}
        event_type = str(event.pop("type", "task_event"))
        payload = dict(event)
        if event_type == "supervisor_approval_requested":
            task["status"] = TaskStatus.AWAITING_APPROVAL.value
        elif event_type == "supervisor_approval_resolved":
            task["status"] = TaskStatus.RUNNING.value
        artifact_path = payload.get("artifact_path")
        if event_type in {"artifact_created", "tool_finished"} and isinstance(artifact_path, str):
            artifact = self.store.register_artifact(
                TaskArtifact(
                    task_id=task_id,
                    path=artifact_path,
                    tool=str(payload.get("tool") or "arani_tool"),
                )
            )
            payload["artifact_id"] = artifact.artifact_id
        typed = TaskEvent(
            session_id=task_id,
            task_id=task_id,
            type=event_type,
            payload=payload,
        )
        task.setdefault("events", []).append(typed.to_legacy_dict())
        task["updated_at"] = _utc_now()
        self.store.append_event(typed)
        self.store.append_checkpoint(TaskCheckpoint(
            task_id=task_id,
            event_sequence=typed.sequence or 1,
            phase=event_type,
            status=TaskStatus(task["status"])
            if task["status"] in VALID_TASK_STATUSES
            else TaskStatus.RUNNING,
        ))
        self.store.save(task)
        return typed.to_legacy_dict()

    def cancel_task(self, task_id: str) -> bool:
        task = self.tasks.get(task_id)
        if not task or task["status"] in {"completed", "failed", "cancelled"}:
            return False
        event = self._cancel_events.setdefault(task_id, threading.Event())
        event.set()
        if task["status"] == "queued":
            task["status"] = "cancelled"
            task["updated_at"] = _utc_now()
            event_data = TaskEvent(session_id=task_id, task_id=task_id, type="task_cancelled", payload={"reason": "cancelled by user"})
            task["events"].append(event_data.to_legacy_dict())
            self.store.append_event(event_data)
            self.store.save(task)
        return True

    def _run_conversational(
        self,
        task_id: str,
        prompt: str,
        history: list[dict[str, Any]],
        intent: str,
        context_note: str | None,
    ) -> dict[str, Any]:
        exact_match = re.match(
            r"^\s*(?:reply|respond|say|answer|return|output)\b.{0,80}\b(?:exactly|only|verbatim)\s*[:=]?\s*(.+?)\s*$",
            prompt,
            re.IGNORECASE | re.DOTALL,
        )
        if exact_match:
            answer = exact_match.group(1).strip()
            if len(answer) >= 2 and answer[0] == answer[-1] and answer[0] in "\"'`":
                answer = answer[1:-1]
            return {"agent": "Arani", "status": "completed", "answer": answer}
        conversation = self.tasks.get(task_id, {}).get("conversation_id")
        if conversation:
            previous = [
                turn for turn in self.tasks.copy().values()
                if turn.get("conversation_id") == conversation and turn.get("status") == "completed"
                and turn.get("id") != task_id and turn.get("conversational")
            ]
            previous.sort(key=lambda turn: turn["created_at"])
            context = [{"user": turn["prompt"][:500], "assistant": turn["messages"][-1]["content"][:1000]}
                       for turn in previous[-3:] if turn.get("messages")]
            if context:
                prompt = f"Past conversation for reference only: {json.dumps(context, ensure_ascii=False)}\nCurrent question: {prompt}"
        if intent == "CHAT":
            llm = AraniLLM()
            answer = llm.generate(
                prompt=prompt,
                system_prompt="You are Arani, a concise local AI coding assistant.",
                temperature=0.3,
                max_tokens=1200,
            )
            return {"agent": "AraniLLM", "status": "completed", "answer": answer}
        llm = AraniLLM()
        answer = llm.generate(prompt=prompt, system_prompt="Answer clearly and accurately.", temperature=0.2, max_tokens=1200)
        return {"agent": "AraniLLM", "status": "completed", "answer": answer}

    def _new_document(self, task_id: str, prompt: str, guidance: str):
        """Use the same limited, create-only Office path as Pi. Other work stays supervised."""
        from core.pi_runtime import PiAgentRuntime, is_large_model
        from core.verified_tasks import VerifiedTask

        config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
        if config.get("agent", {}).get("runtime") != "pi":
            return None
        model = AraniLLM(role="coder")
        if is_large_model(model, config):
            return None
        runtime = PiAgentRuntime(llm=model, config=config,
                                 registry=build_registry(workspace_root=str(WORKSPACE_ROOT), config=config),
                                 cancel_event=self._cancel_events[task_id],
                                 progress_callback=lambda event: self.emit(task_id, event))
        allowed = {t["name"]: t for t in runtime.registry.list_tools()
                   if t["name"] in {"create_pptx_presentation", "create_docx_document"}}
        return VerifiedTask(runtime, allowed, guidance).run("documents", prompt, False)

    def run_task(self, task_id: str, prompt: str, mode: str, context_note: str | None) -> None:
        task = self.tasks.get(task_id)
        if not task:
            return
        self._cancel_events.setdefault(task_id, threading.Event())
        if task["status"] == "cancelled" or self._cancel_events.get(task_id, threading.Event()).is_set():
            task["status"] = "cancelled"
            task["updated_at"] = _utc_now()
            self.store.save(task)
            return
        now = _utc_now()
        task["status"] = "running"
        task["active_agent"] = "AraniLLM" if mode == "chat" else "OrchestratorAgent"
        task["updated_at"] = now
        started = TaskEvent(session_id=task_id, task_id=task_id, type="task_started", payload={"task": prompt[:200]})
        task["events"].append(started.to_legacy_dict())
        self.store.append_event(started)
        self.store.append_checkpoint(TaskCheckpoint(task_id=task_id, event_sequence=started.sequence or 1, phase="task_started", status=TaskStatus.RUNNING))
        self.store.save(task)
        try:
            from integrations.plugins.manager import plugin_command, run_plugin_command
            command = plugin_command(prompt) if mode != "chat" else None
            if mode == "chat":
                intent = "CHAT"
            elif command:
                routing = {"feature": "plugins"}
                intent = "TASK"
            else:
                routing = AraniRouter().classify(prompt)
                intent = routing.get("intent", "TASK")
            from core.harness_learning import ExperienceLibrary, ExperienceReflector, infer_domain
            library = ExperienceLibrary(ROOT / "data/harness_library")
            guidance = ""
            result = None
            if intent == "TASK":
                guidance = library.retrieve_guidance(domain=infer_domain(prompt), query=prompt)
                if guidance:
                    self.emit(task_id, {"type": "harness_guidance_retrieved", "domain": infer_domain(prompt)})
            if command:
                config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
                result = run_plugin_command(build_registry(workspace_root=str(WORKSPACE_ROOT), config=config), command)
            elif mode != "chat" and intent == "TASK" and routing.get("feature") == "document_generation":
                result = self._new_document(task_id, prompt, guidance)
                if result is not None:
                    task["active_agent"] = "PiAgentRuntime"
            if mode == "chat" or intent in {"CHAT", "QUESTION"}:
                task["conversational"] = True
                result = self._run_conversational(task_id, prompt, task["messages"], intent, context_note)
            elif result is None:
                from agents.orchestrator_agent import OrchestratorAgent
                agent = OrchestratorAgent(
                    arani_agent_options={
                        "cancel_event": self._cancel_events[task_id],
                        "mcp_approval_callback": self._approval_broker.request,
                        "arani_upgrade_approval_callback": make_arani_upgrade_approval_callback(
                            self._approval_broker.request
                        ),
                    },
                    progress_callback=lambda event: self.emit(task_id, event),
                    risk_approval_callback=self._approval_broker.request,
                )
                result = agent.run(
                    prompt,
                    context={"task_id": task_id, "experience_guidance": guidance},
                    thread_id=f"ui:{task_id}:{uuid.uuid4()}",
                )
                if isinstance(result, str):
                    result = {"agent": "AraniAgent", "status": "completed", "answer": result}
            if intent == "TASK" and not self._cancel_events[task_id].is_set():
                try:
                    learned = ExperienceReflector(library).reflect_and_record(prompt, result, task_id=task_id)
                    if learned:
                        self.emit(task_id, {"type": "harness_lesson_learned", "domain": learned["domain"],
                                            "cue": learned["cue"]})
                except (OSError, ValueError, TypeError):
                    self.emit(task_id, {"type": "harness_record_failed"})
            if self._cancel_events.get(task_id, threading.Event()).is_set():
                task["status"] = "cancelled"
                task["result"] = {"status": "cancelled"}
                task["messages"].append({"id": str(uuid.uuid4()), "role": "assistant", "content": "Task was cancelled and has not been reported as completed.", "at": _utc_now()})
            else:
                status = str(result.get("status", "completed")) if isinstance(result, dict) else "completed"
                task["status"] = (
                    "failed"
                    if status in {"failed", "planning_failed", "approval_denied"}
                    else status
                    if status in VALID_TASK_STATUSES
                    else "failed"
                )
                task["result"] = result
                answer = result.get("answer") if isinstance(result, dict) else str(result)
                if not answer:
                    answer = json.dumps(result, ensure_ascii=False, default=str)
                task["messages"].append({"id": str(uuid.uuid4()), "role": "assistant", "content": str(answer), "at": _utc_now()})
                finished = TaskEvent(
                    session_id=task_id,
                    task_id=task_id,
                    type="task_failed"
                    if task["status"] in {"failed", "planning_failed"}
                    else "task_completed"
                    if task["status"] == "completed"
                    else "task_finished",
                    payload={"answer": str(answer)[:4000], "status": task["status"]},
                )
                task["events"].append(finished.to_legacy_dict())
                self.store.append_event(finished)
        except Exception as exc:
            if not self._cancel_events.get(task_id, threading.Event()).is_set():
                task["status"] = "failed"
                task["error"] = str(exc)
                task["messages"].append({"id": str(uuid.uuid4()), "role": "assistant", "content": f"Arani could not complete the task: {exc}", "at": _utc_now()})
        finally:
            task["active_agent"] = None
            task["updated_at"] = _utc_now()
            self.store.save(task)


dashboard = Dashboard()
approval_broker = dashboard._approval_broker


def origin_allowed(request: Request) -> bool:
    origin = request.headers.get("origin")
    return origin is None or origin in ALLOWED_ORIGINS


def require_safe_origin(request: Request) -> Response | None:
    import hmac, os
    if not origin_allowed(request):
        return JSONResponse({"detail": "Origin is not allowed."}, status_code=403)
    api_token = os.environ.get("ARANI_API_TOKEN", "").strip()
    if api_token:
        auth = request.headers.get("authorization", "")
        supplied = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not supplied or not hmac.compare_digest(supplied, api_token):
            return JSONResponse({"detail": "Unauthorized: invalid or missing Bearer token."}, status_code=401)
    return None


async def health(request: Request) -> Response:
    model = _local_model_status()
    return JSONResponse({"status": "ok", "model": model})


async def dashboard_endpoint(request: Request) -> Response:
    model = _local_model_status()
    tasks = dashboard.store.list_recent(limit=25, recover_interrupted=False)
    active = sum(1 for task in tasks if task["status"] in {"queued", "planning", "running", "verifying", "awaiting_approval"})
    return JSONResponse({
        "model": model,
        "git": {"branch": "local", "status": "available"},
        "telemetry": telemetry.collect_telemetry(WORKSPACE_ROOT, ROOT, model["endpoint"], active_tasks=active),
        "services": {"arani": "running", "foundry": model["state"]},
        "agents": get_agents(),
        "active_tasks": active,
    })


async def list_tasks(request: Request) -> Response:
    status = request.query_params.get("status")
    if status and status not in VALID_TASK_STATUSES:
        return JSONResponse({"detail": "Unknown task status."}, status_code=400)
    try:
        limit = int(request.query_params.get("limit", "50"))
        offset = int(request.query_params.get("offset", "0"))
    except ValueError:
        return JSONResponse({"detail": "Invalid pagination."}, status_code=400)
    if limit < 1 or offset < 0:
        return JSONResponse({"detail": "Invalid pagination."}, status_code=400)
    items = dashboard.store.list_recent(limit=max(limit + offset, 500), recover_interrupted=False)
    if status:
        items = [item for item in items if item["status"] == status]
    return JSONResponse({"tasks": items[offset:offset + limit], "limit": limit, "offset": offset})


async def get_task(request: Request) -> Response:
    task_id = request.path_params["task_id"]
    task = dashboard.tasks.get(task_id) or dashboard.store.get(task_id)
    if not task:
        return JSONResponse({"detail": "Task not found."}, status_code=404)
    return JSONResponse(task)


async def submit_task(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"detail": "Invalid JSON."}, status_code=400)
    prompt = payload.get("prompt") or payload.get("objective") or payload.get("task")
    mode = payload.get("mode", "agent")
    session_id = payload.get("session_id")
    conversation_id = payload.get("conversation_id")
    if conversation_id is not None and (not isinstance(conversation_id, str) or not 1 <= len(conversation_id) <= 128):
        return JSONResponse({"detail": "Invalid conversation ID."}, status_code=400)
    if not isinstance(prompt, str) or not prompt.strip():
        return JSONResponse({"detail": "Prompt cannot be empty."}, status_code=400)
    idempotency_key = request.headers.get("idempotency-key")
    request_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
    try:
        if idempotency_key:
            task_id, created = dashboard.submit_idempotent(prompt, mode, idempotency_key, request_hash, conversation_id)
            status_code = 202 if created else 200
        else:
            task_id = dashboard.submit(prompt, mode, session_id=session_id, conversation_id=conversation_id)
            created = True
            status_code = 202
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    return JSONResponse({"id": task_id, "task_id": task_id, "replayed": not created}, status_code=status_code)


async def cancel_task_endpoint(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    task_id = request.path_params["task_id"]
    if dashboard.cancel_task(task_id):
        return JSONResponse({"cancelled": True, "id": task_id})
    return JSONResponse({"detail": "Task is not cancellable."}, status_code=409)


async def task_events(request: Request) -> Response:
    task_id = request.path_params["task_id"]
    if not dashboard.store.get(task_id):
        return JSONResponse({"detail": "Task not found."}, status_code=404)
    try:
        after = int(request.query_params.get("after", "0"))
        limit = int(request.query_params.get("limit", "100"))
    except ValueError:
        return JSONResponse({"detail": "Invalid cursor."}, status_code=400)
    if after < 0 or limit < 1:
        return JSONResponse({"detail": "Invalid cursor."}, status_code=400)
    events = dashboard.store.list_events(task_id, after=after, limit=limit)
    next_cursor = events[-1]["sequence"] if events else after
    return JSONResponse({"events": events, "next_cursor": next_cursor})


async def task_checkpoints(request: Request) -> Response:
    task_id = request.path_params["task_id"]
    try:
        limit = int(request.query_params.get("limit", "50"))
    except ValueError:
        return JSONResponse({"detail": "Invalid limit."}, status_code=400)
    if limit < 1:
        return JSONResponse({"detail": "Invalid limit."}, status_code=400)
    checkpoints = [item.model_dump(mode="json") for item in dashboard.store.list_checkpoints(task_id, limit)]
    return JSONResponse({"checkpoints": checkpoints, "automatic_replay": False})


async def list_sessions(request: Request) -> Response:
    try:
        limit = int(request.query_params.get("limit", "50"))
    except ValueError:
        return JSONResponse({"detail": "Invalid limit."}, status_code=400)
    if limit < 1:
        return JSONResponse({"detail": "Invalid limit."}, status_code=400)
    return JSONResponse({"sessions": dashboard.store.list_sessions(limit)})


async def get_session(request: Request) -> Response:
    session_id = request.path_params["session_id"]
    session = dashboard.store.get(session_id)
    if not session:
        return JSONResponse({"detail": "Session not found."}, status_code=404)
    return JSONResponse(session)


def get_agents() -> list[dict[str, Any]]:
    names = [
        ("OrchestratorAgent", "Coordinates specialists and verification."),
        ("PlannerAgent", "Creates bounded execution plans."),
        ("DeveloperAgent", "Implements and verifies code changes."),
        ("ResearchAgent", "Performs bounded research."),
        ("TesterAgent", "Runs and diagnoses tests."),
        ("VerifierAgent", "Checks completion evidence."),
    ]
    return [{"name": name, "description": desc, "status": "available"} for name, desc in names]


async def agents(request: Request) -> Response:
    return JSONResponse({"agents": get_agents()})


def _configured_registry():
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    return build_registry(workspace_root=str(WORKSPACE_ROOT), config=config)


async def tools(request: Request) -> Response:
    registry = _configured_registry()
    return JSONResponse({"tools": registry.list_tools()})


async def telemetry_endpoint(request: Request) -> Response:
    model = _local_model_status()
    active = sum(1 for task in dashboard.store.list_recent(limit=500, recover_interrupted=False) if task["status"] in {"queued", "planning", "running", "verifying"})
    from core.telemetry import summarize_telemetry
    data = telemetry.collect_telemetry(WORKSPACE_ROOT, ROOT, model["endpoint"], active_tasks=active)
    data["events_summary"] = summarize_telemetry(ROOT / "data" / "telemetry")
    return JSONResponse({"telemetry": data})


def _workspace_path(relative: str) -> tuple[Path | None, str | None]:
    if not isinstance(relative, str) or "\x00" in relative:
        return None, "Invalid workspace path."
    root = WORKSPACE_ROOT.resolve()
    target = (root / relative).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None, "Workspace path escaped the configured root."
    return target, None


async def workspace_tree(request: Request) -> Response:
    scope = request.query_params.get("scope", "repo")
    root = ROOT if scope == "repo" else WORKSPACE_ROOT
    if not root.exists():
        return JSONResponse({"entries": []})
    entries = []
    for path in sorted(root.iterdir(), key=lambda item: item.name.lower())[:500]:
        entries.append({"name": path.name, "path": str(path.relative_to(root)).replace("\\", "/"), "kind": "directory" if path.is_dir() else "file"})
    return JSONResponse({"entries": entries})


async def workspace_file(request: Request) -> Response:
    scope = request.query_params.get("scope", "repo")
    relative = request.query_params.get("path", "")
    root = ROOT if scope == "repo" else WORKSPACE_ROOT
    target = (root / relative).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return JSONResponse({"detail": "Path escaped the workspace."}, status_code=400)
    if not target.is_file():
        return JSONResponse({"detail": "File not found."}, status_code=404)
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return JSONResponse({"detail": "File is not UTF-8 text."}, status_code=415)
    return JSONResponse({"path": relative, "content": content})


async def workspace_search(request: Request) -> Response:
    query = request.query_params.get("q", "").strip()
    scope = request.query_params.get("scope", "repo")
    root = ROOT if scope == "repo" else WORKSPACE_ROOT
    matches = []
    skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", "backups", "patch_backups", "dist"}
    if query and root.exists():
        import os
        needle = query.lower()
        for current_root, dirs, files in os.walk(root):
            if scope == "repo" and Path(current_root) == root:
                dirs[:] = [d for d in dirs if d not in {"results", "release", "qualified", "qualification"}]
            dirs[:] = [d for d in sorted(dirs) if d not in skip_dirs
                       and not (Path(current_root) / d).is_junction()]
            for filename in sorted(files):
                if len(matches) >= 100:
                    return JSONResponse({"matches": matches})
                path = Path(current_root) / filename
                if filename.lower().startswith(".env") or path.suffix.lower() in {
                    ".db", ".sqlite", ".sqlite3", ".key", ".pem", ".whl", ".zip", ".exe", ".dll"
                }:
                    continue
                try:
                    if path.is_symlink() or path.stat().st_size > 1_000_000:
                        continue
                    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                        if needle in line.lower():
                            matches.append({"path": str(path.relative_to(root)).replace("\\", "/"), "line": line_no, "text": line[:300]})
                            break
                except (UnicodeDecodeError, OSError):
                    continue
    return JSONResponse({"matches": matches})


async def git_diff(request: Request) -> Response:
    relative = request.query_params.get("path")
    args = ["git", "--no-pager", "diff", "--", relative] if relative else ["git", "--no-pager", "diff"]
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=10)
    history_args = ["git", "--no-pager", "log", "-5", "--oneline"]
    history = subprocess.run(history_args, cwd=ROOT, capture_output=True, text=True, timeout=10)
    return JSONResponse({
        "path": relative or ".",
        "diff": result.stdout,
        "history": [line for line in history.stdout.splitlines() if line.strip()],
    })


async def capabilities(request: Request) -> Response:
    registry = _configured_registry()
    return JSONResponse({"tools": registry.list_tools(), "agents": get_agents()})


async def approvals_history(request: Request) -> Response:
    try:
        limit = int(request.query_params.get("limit", "100"))
    except ValueError:
        limit = 100
    return JSONResponse({"approvals": dashboard.store.list_approval_history(limit)})


async def pending_approvals(request: Request) -> Response:
    return JSONResponse({"approvals": approval_broker.list()})


async def resolve_approval(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse({"detail": "Invalid JSON."}, status_code=400)
    approved = payload.get("approved")
    if not isinstance(approved, bool):
        return JSONResponse({"detail": "The approved field must be a boolean."}, status_code=400)
    approval_id = request.path_params["approval_id"]
    if not approval_broker.resolve(approval_id, approved):
        return JSONResponse({"detail": "Approval request not found or already resolved."}, status_code=404)
    return JSONResponse({"resolved": True, "approved": approved})


async def plugin_catalog(request: Request) -> Response:
    from integrations.plugins.manager import PluginManager

    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    manager = PluginManager(ROOT / "plugins", ROOT / "data/arani_plugins.json")
    if request.method == "POST":
        try:
            body = await request.json()
            if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
                raise ValueError("Expected a boolean enabled flag.")
            manager.set_enabled(request.path_params["plugin_id"], body["enabled"])
        except (ValueError, OSError) as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
    from integrations.plugins.manager import catalog_snapshot
    return JSONResponse(catalog_snapshot(manager, ROOT))


async def artifacts_list(request: Request) -> Response:
    task_id = request.query_params.get("task_id")
    artifacts = [
        item.model_dump(mode="json")
        for item in dashboard.store.list_artifacts(task_id)
    ]
    return JSONResponse({"artifacts": artifacts})


async def artifact_download(request: Request) -> Response:
    artifact_id = request.path_params["artifact_id"]
    artifact = dashboard.store.get_artifact(artifact_id)
    if not artifact:
        return JSONResponse({"detail": "Artifact not found."}, status_code=404)
    target, error = _workspace_path(artifact["path"])
    if error:
        return JSONResponse({"detail": error}, status_code=403)
    if not target or not target.is_file():
        return JSONResponse({"detail": "Artifact is outside the workspace or missing."}, status_code=403)
    return FileResponse(target, filename=target.name)


async def workspace_create(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    relative = payload.get("path")
    target, error = _workspace_path(relative)
    if error:
        return JSONResponse({"detail": error}, status_code=400)
    kind = payload.get("kind", "file")
    if kind == "directory":
        target.mkdir(parents=True, exist_ok=True)
        return JSONResponse({"path": relative, "kind": "directory"}, status_code=201)
    target.parent.mkdir(parents=True, exist_ok=True)
    content = payload.get("content", "")
    if target.exists():
        return JSONResponse({"detail": "File already exists."}, status_code=409)
    target.write_text(content, encoding="utf-8")
    return JSONResponse({"path": relative, "kind": "file"}, status_code=201)


async def workspace_save(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    target, error = _workspace_path(payload.get("path"))
    if error:
        return JSONResponse({"detail": error}, status_code=400)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload.get("content", ""), encoding="utf-8")
    return JSONResponse({"path": payload.get("path"), "saved": True})


async def workspace_raw(request: Request) -> Response:
    target, error = _workspace_path(request.query_params.get("path", ""))
    if error:
        return JSONResponse({"detail": error}, status_code=400)
    if not target or not target.is_file():
        return JSONResponse({"detail": "File not found."}, status_code=404)
    suffix = target.suffix.lower()
    media = "image/svg+xml" if suffix == ".svg" else ("text/plain" if suffix in {".txt", ".md", ".csv"} else "application/octet-stream")
    return Response(target.read_bytes(), media_type=media)


def _schedule_store() -> SchedulerStore:
    return SchedulerStore(ROOT / "data" / "arani_scheduler.db")


def _schedule_engine(store: SchedulerStore):
    from core.scheduler.engine import SchedulerEngine
    return SchedulerEngine(store, executor=lambda job: None)


async def schedule_retry(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    job_id = request.path_params["job_id"]
    try:
        engine = _schedule_engine()
    except TypeError:
        engine = _schedule_engine(_schedule_store())
    job = engine.requeue_failed_job(job_id)
    if not job:
        job = engine.store.get_job(job_id)
        if not job:
            return JSONResponse({"detail": "Scheduled job not found."}, status_code=404)
        return JSONResponse({"detail": "Only failed jobs can be retried."}, status_code=409)
    return JSONResponse({"job": job.to_dict()})


async def terminal_clear(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    return JSONResponse({"cleared": True})


_integration_store: Any = None


def _integration_store_factory() -> FeatureIntegrationStore:
    global _integration_store
    if callable(_integration_store):
        return _integration_store()
    if _integration_store is None:
        _integration_store = FeatureIntegrationStore(ROOT / "data" / "arani_integrations.db")
    return _integration_store


async def integration_plan(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    store = _integration_store_factory()
    try:
        plan = store.create_plan(
            source_ref=str(payload.get("source_ref", "")),
            title=str(payload.get("goal", "Integration plan")),
            summary=str(payload.get("goal", "")),
            features=payload.get("features", []),
        )
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    return JSONResponse({"plan": plan}, status_code=201)


async def integration_decide(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    store = _integration_store_factory()
    plan_id = request.path_params["plan_id"]
    feature_id = request.path_params["feature_id"]
    try:
        feature = store.decide_feature(plan_id, feature_id, bool(payload.get("approved")), str(payload.get("note", "")))
    except Exception as exc:
        return JSONResponse({"detail": str(exc)}, status_code=404)
    return JSONResponse({"feature": feature})


async def integration_implement(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    store = _integration_store_factory()
    plan_id = request.path_params["plan_id"]
    feature_id = request.path_params["feature_id"]
    feature = store.get_feature(plan_id, feature_id)
    if not feature:
        return JSONResponse({"detail": "Feature not found."}, status_code=404)
    if feature["status"] != "approved":
        return JSONResponse({"detail": "Feature requires approval."}, status_code=409)
    try:
        updated = store.update_feature_execution(
            plan_id,
            feature_id,
            "implementing",
            "Implementation queued by local UI.",
        )
    except Exception as exc:
        return JSONResponse({"detail": str(exc)}, status_code=409)
    return JSONResponse({"feature": updated})


async def integrations_list(request: Request) -> Response:
    return JSONResponse({"plans": _integration_store_factory().list_plans()})


def _profile_store() -> AraniProfileStore:
    return AraniProfileStore(ROOT / "memory")


async def codex_get(request: Request) -> Response:
    return JSONResponse({"codex": _profile_store().read_all()})


async def codex_update(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    try:
        content = _profile_store().write(str(payload.get("kind")), str(payload.get("content", "")))
    except ValueError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    return JSONResponse({"codex": _profile_store().read_all(), "updated": content[:64]})


async def promote_playbook(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    session = dashboard.store.get(str(payload.get("session_id", "")))
    if not session:
        return JSONResponse({"detail": "Session not found."}, status_code=404)
    name = str(payload.get("name", "")).strip()
    if not name:
        return JSONResponse({"detail": "Playbook name cannot be empty."}, status_code=400)
    data = {"prompt": session.get("prompt"), "result": session.get("result"), "source_session": session["id"]}
    playbook = dashboard.store.save_playbook(name, data)
    return JSONResponse({"playbook": playbook}, status_code=201)


async def playbooks_list(request: Request) -> Response:
    return JSONResponse({"playbooks": dashboard.store.list_playbooks()})


async def schedule_natural(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    expression = str(payload.get("expression", "")).strip().lower()
    task = str(payload.get("task", "")).strip()
    from core.scheduler.nl_cron import parse_natural_schedule
    try:
        parsed = parse_natural_schedule(expression)
        interval = parsed.get("interval_seconds")
        if not task or not interval:
            raise ValueError("An interval and task are required.")
        first = parsed.get("run_at") or (datetime.now(timezone.utc) + timedelta(seconds=interval)).isoformat()
    except (ValueError, OverflowError):
        return JSONResponse({"detail": "Unsupported schedule expression."}, status_code=400)
    job = ScheduledJob(
        name=task[:140],
        task=task,
        schedule_type="interval",
        interval_seconds=interval,
        run_at=first,
        next_run=first,
    )
    store = _schedule_store()
    store.save_job(job)
    return JSONResponse({
        "parsed": {"interval_seconds": interval, "next_run": first},
        "job": job.to_dict(),
    }, status_code=201)


def _knowledge_store() -> KnowledgeStore:
    config = {}
    try:
        config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        pass
    model = config.get("model", {})
    return KnowledgeStore(
        ROOT / "data" / "arani_knowledge.db",
        WORKSPACE_ROOT,
        embedding_model=model.get("embedding_model"),
        model_url=model.get("base_url", "http://127.0.0.1:64733/v1"),
    )


async def knowledge_index(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    payload = await request.json()
    try:
        document = _knowledge_store().index_file(str(payload.get("path", "")))
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        return JSONResponse({"detail": str(exc)}, status_code=400)
    return JSONResponse({"document": document}, status_code=201)


async def knowledge_search(request: Request) -> Response:
    query = request.query_params.get("q", "")
    mode = request.query_params.get("mode", "keyword")
    store = _knowledge_store()
    if not isinstance(query, str) or not query.strip() or len(query.strip()) < 2:
        return JSONResponse({"detail": "A search query is required."}, status_code=400)
    try:
        results = store.search(query, mode=mode)
    except RuntimeError as exc:
        if "embedding model" in str(exc).lower():
            return JSONResponse({"error": str(exc)}, status_code=409)
        return JSONResponse({"error": str(exc)}, status_code=409)
    return JSONResponse({
        "query": query,
        "mode": mode,
        "semantic_search_configured": bool(store.embedding_model),
        "results": results,
    })


async def knowledge_status(request: Request) -> Response:
    store = _knowledge_store()
    return JSONResponse({
        "keyword_search": True,
        "semantic_search_configured": bool(store.embedding_model),
    })


async def knowledge_documents(request: Request) -> Response:
    try:
        limit = int(request.query_params.get("limit", "50"))
        offset = int(request.query_params.get("offset", "0"))
    except ValueError:
        return JSONResponse({"detail": "Invalid pagination."}, status_code=400)
    return JSONResponse({"documents": _knowledge_store().list_documents(limit, offset)})


async def knowledge_delete(request: Request) -> Response:
    blocked = require_safe_origin(request)
    if blocked:
        return blocked
    document_id = request.path_params["document_id"]
    deleted = _knowledge_store().delete_document(document_id)
    return JSONResponse({"deleted": deleted})


async def recall(request: Request) -> Response:
    query = request.query_params.get("q", "").strip()
    knowledge_mode = request.query_params.get("knowledge_mode", "keyword")
    store = _knowledge_store()
    if knowledge_mode == "semantic" and not store.embedding_model:
        return JSONResponse({"error": "No local embedding model is configured."}, status_code=409)
    profile_hits = _profile_store().search_notes(query)
    sessions = dashboard.store.list_recent(limit=100, recover_interrupted=False)
    session_hits = []
    for session in sessions:
        text = f"{session.get('prompt', '')} {json.dumps(session.get('result', {}), default=str)}"
        if query.lower() in text.lower():
            session_hits.append({"session_id": session["id"], "prompt": session["prompt"], "status": session["status"]})
    knowledge_hits = []
    if query:
        try:
            knowledge_hits = store.search(query, mode=knowledge_mode)
        except RuntimeError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)
    return JSONResponse({
        "query": query,
        "recall": profile_hits + session_hits,
        "sessions": [{"id": item["session_id"], "prompt": item["prompt"], "status": item["status"]} for item in session_hits],
        "knowledge": knowledge_hits,
    })


routes = [
    Route("/api/v1/health", health),
    Route("/api/v1/plugins", plugin_catalog),
    Route("/api/v1/plugins/{plugin_id}", plugin_catalog, methods=["POST"]),
    Route("/api/v1/chat", submit_task, methods=["POST"]),
    Route("/api/v1/tasks", submit_task, methods=["POST"]),
    Route("/api/v1/tasks", list_tasks),
    Route("/api/v1/dashboard", dashboard_endpoint),
    Route("/api/v1/tasks/{task_id}", get_task),
    Route("/api/v1/tasks/{task_id}/cancel", cancel_task_endpoint, methods=["POST"]),
    Route("/api/v1/tasks/{task_id}/events", task_events),
    Route("/api/v1/tasks/{task_id}/checkpoints", task_checkpoints),
    Route("/api/health", health),
    Route("/api/dashboard", dashboard_endpoint),
    Route("/api/tasks", list_tasks),
    Route("/api/tasks", submit_task, methods=["POST"]),
    Route("/api/tasks/{task_id}", get_task),
    Route("/api/tasks/{task_id}/cancel", cancel_task_endpoint, methods=["POST"]),
    Route("/api/tasks/{task_id}/events", task_events),
    Route("/api/tasks/{task_id}/checkpoints", task_checkpoints),
    Route("/api/sessions", list_sessions),
    Route("/api/sessions/{session_id}", get_session),
    Route("/api/agents", agents),
    Route("/api/tools", tools),
    Route("/api/capabilities", capabilities),
    Route("/api/telemetry", telemetry_endpoint),
    Route("/api/workspace/tree", workspace_tree),
    Route("/api/workspace/file", workspace_file),
    Route("/api/workspace/search", workspace_search),
    Route("/api/workspace/create", workspace_create, methods=["POST"]),
    Route("/api/workspace/save", workspace_save, methods=["POST"]),
    Route("/api/workspace/raw", workspace_raw),
    Route("/api/git/diff", git_diff),
    Route("/api/approvals/history", approvals_history),
    Route("/api/approvals", pending_approvals),
    Route("/api/approvals/{approval_id}/resolve", resolve_approval, methods=["POST"]),
    Route("/api/artifacts", artifacts_list),
    Route("/api/artifacts/{artifact_id}", artifact_download),
    Route("/api/v1/artifacts/{artifact_id}", artifact_download),
    Route("/api/schedule/{job_id}/retry", schedule_retry, methods=["POST"]),
    Route("/api/schedule/natural", schedule_natural, methods=["POST"]),
    Route("/api/terminal/clear", terminal_clear, methods=["POST"]),
    Route("/api/integrations/plan", integration_plan, methods=["POST"]),
    Route("/api/integrations", integrations_list),
    Route("/api/integrations/{plan_id}/features/{feature_id}/decide", integration_decide, methods=["POST"]),
    Route("/api/integrations/{plan_id}/features/{feature_id}/implement", integration_implement, methods=["POST"]),
    Route("/api/codex", codex_get),
    Route("/api/codex", codex_update, methods=["POST"]),
    Route("/api/playbooks/from-session", promote_playbook, methods=["POST"]),
    Route("/api/playbooks", playbooks_list),
    Route("/api/recall", recall),
    Route("/api/knowledge/index", knowledge_index, methods=["POST"]),
    Route("/api/knowledge/search", knowledge_search),
    Route("/api/knowledge/status", knowledge_status),
    Route("/api/knowledge/documents", knowledge_documents),
    Route("/api/knowledge/documents/{document_id}", knowledge_delete, methods=["DELETE"]),
]

app = Starlette(routes=routes)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.replace("http://127.0.0.1:8765", "http://127.0.0.1:5173") for origin in ALLOWED_ORIGINS],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)
