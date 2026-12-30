"""
FastAPI Gateway backend for Arani CLI & Desktop/Web UI (`api/app.py`).

Provides:
- Non-blocking background execution via AraniGatewayHub + asyncio.to_thread
- Real JSON Server-Sent Events (SSE) streaming and cooperative task cancellation
- Live Foundry model discovery & tiered chat/task model routing telemetry
- Local Arani Codex triad (`SOUL.md`, `USER.md`, `MEMORY.md`), Hybrid Recall, and Automation Triggers
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import threading
from typing import Any, AsyncGenerator, Optional
import uuid

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field
from typing import Literal

from agents.orchestrator_agent import OrchestratorAgent
from api.schemas import (
    ChatRequest,
    ChatResponse,
    CodexUpdateRequest,
    HealthResponse,
    TaskListResponse,
    TaskResponse,
    TriggerFireRequest,
    TriggerRegisterRequest,
)
from api.task_store import TaskStore
from core.step_plan import checkpoint, execute_steps, steps_for
from core.gateway import AraniGatewayHub
from core.arani_approval import make_arani_upgrade_approval_callback
from core.llm import AraniLLM
from core.observability import configure_langsmith, get_observability_status
from core.ws_protocol import WSConnectionHub, WSIdempotencyCache, WSRequestFrame, WSResponseFrame, ws_json_schema
from integrations.channels.adapters import ChannelRegistry
from integrations.channels.email_watcher import parse_gmail_pubsub_payload
from memory.arani_profile import AraniProfileStore
from memory.manager import MemoryManager
from ui.session_store import UISessionStore


ARANI_ROOT = Path(__file__).resolve().parents[1]
task_store: TaskStore = TaskStore(
    persistence=UISessionStore(ARANI_ROOT / "data" / "arani_ui_sessions.db")
)
llm: Optional[AraniLLM] = None
orchestrator: Optional[OrchestratorAgent] = None
gateway: AraniGatewayHub = AraniGatewayHub()
ws_hub: WSConnectionHub = WSConnectionHub()
ws_idempotency: WSIdempotencyCache = WSIdempotencyCache(store=task_store.persistence)
_background_tasks: set[asyncio.Task] = set()
_active_plans: set[str] = set()


def _spawn_background(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task
LOCAL_UI_ORIGINS = (
    f"http://127.0.0.1:{int(os.environ.get('ARANI_PORT', '8765'))}",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8765",
    "http://127.0.0.1:8765",
)


class ApiApprovalBroker:
    """Block a supervised workflow until a local API client resolves approval."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending: dict[str, dict[str, Any]] = {}
        self._waiters: dict[str, threading.Event] = {}
        self._results: dict[str, bool] = {}

    def request(self, kind: str, details: dict[str, Any]) -> bool:
        approval_id = str(uuid.uuid4())
        event = threading.Event()
        with self._lock:
            self._pending[approval_id] = {
                "id": approval_id,
                "kind": kind,
                "details": dict(details),
            }
            self._waiters[approval_id] = event
        signaled = event.wait(timeout=300)
        with self._lock:
            approved = self._results.pop(approval_id, False)
            self._pending.pop(approval_id, None)
            self._waiters.pop(approval_id, None)
        return approved if signaled else False

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._pending.values())

    def resolve(self, approval_id: str, approved: bool) -> bool:
        with self._lock:
            event = self._waiters.get(approval_id)
            if event is None:
                return False
            self._results[approval_id] = approved
        event.set()
        return True


api_approval_broker = ApiApprovalBroker()


def _check_local_origin(request: Request) -> None:
    """Block browser mutations from origins outside Arani's local UI."""
    origin = request.headers.get("origin")
    if not origin:
        return
    if origin not in LOCAL_UI_ORIGINS:
        raise HTTPException(status_code=403, detail="Cross-origin mutation blocked by Arani Gateway policy.")


async def execute_task_background(
    task_id: str,
    prompt: str,
    mode: str = "auto",
    conversation_id: str | None = None,
    previous: tuple[str, ...] = (),
):
    """Execute a request non-blockingly through AraniGatewayHub and publish real JSON SSE events."""
    loop = asyncio.get_running_loop()
    cancel_event = task_store.get_cancel_event(task_id)

    def _emit_from_worker(evt: dict[str, Any]) -> None:
        evt_copy = dict(evt)
        evt_type = str(evt_copy.pop("type", "progress"))

        async def _publish_progress() -> None:
            if evt_type == "artifact_created" and evt_copy.get("artifact_path") and task_store.persistence:
                from core.contracts import TaskArtifact
                artifact = task_store.persistence.register_artifact(
                    TaskArtifact(task_id=task_id, path=evt_copy["artifact_path"], tool=str(evt_copy.get("tool") or "arani_tool")))
                evt_copy["artifact_id"] = artifact.artifact_id
            if evt_type == "supervisor_approval_requested":
                await task_store.update_status(task_id, "awaiting_approval")
            elif evt_type == "supervisor_approval_resolved":
                await task_store.update_status(task_id, "running")
            await task_store.add_event(task_id, evt_type, evt_copy)

        pending = asyncio.run_coroutine_threadsafe(
            _publish_progress(),
            loop,
        )
        if evt_type == "artifact_created" or evt_type.startswith("plan_step_"):
            pending.result(timeout=10)

    try:
        steps = steps_for(prompt) if mode != "chat" else []
        if steps:
            _active_plans.add(task_id)
            await task_store.add_event(task_id, "plan_opened", {"conversation_id": conversation_id, "total": len(steps), "steps": steps})
        await task_store.update_status(task_id, "planning")
        await task_store.add_event(task_id, "task_started", {"prompt": prompt, "mode": mode})
        await task_store.add_message(task_id, "user", prompt)

        if cancel_event is not None and cancel_event.is_set():
            return

        await task_store.update_status(task_id, "running")

        def _run_sync() -> dict[str, Any]:
            if llm is None and orchestrator is None and gateway._orchestrator_factory is None:
                return {
                    "status": "failed",
                    "intent": "UNAVAILABLE",
                    "answer": f"Arani backend not initialized yet. Request: {prompt}",
                }
            # Preserve direct orchestrator override when injected cleanly (e.g., tests or custom lifecycle).
            hub = gateway
            if orchestrator is not None and hub._orchestrator_factory is None:
                hub = AraniGatewayHub(
                    arani_root=gateway.arani_root,
                    config=gateway.config,
                    llm_factory=gateway._llm_factory,
                    orchestrator_factory=lambda: orchestrator,
                )
                hub.constraint_ledger = gateway.constraint_ledger
            if steps:
                return execute_steps(
                    steps,
                    lambda instruction, i: hub.handle_request(
                        instruction, mode="agent", thread_id=f"{task_id}-{i}",
                        conversation_id=conversation_id or task_id, event_callback=_emit_from_worker,
                        cancel_event=cancel_event),
                    _emit_from_worker, lambda: bool(cancel_event and cancel_event.is_set()), previous,
                    publish=lambda path, answer: hub.publish_report(
                        path, answer, recovering=bool(previous), event_callback=_emit_from_worker, cancel_event=cancel_event,
                        conversation_id=conversation_id))
            if mode == "auto" and hasattr(hub, "handle_message"):
                return hub.handle_message(
                    prompt,
                    "api",
                    conversation_id or task_id,
                    event_callback=_emit_from_worker,
                    cancel_event=cancel_event,
                )
            return hub.handle_request(
                prompt,
                mode=mode,
                event_callback=_emit_from_worker,
                cancel_event=cancel_event,
                thread_id=task_id,
                conversation_id=conversation_id,
            )

        outcome = await asyncio.to_thread(_run_sync)
        if cancel_event is not None and cancel_event.is_set():
            await task_store.add_message(task_id, "assistant", "Task cancelled before completion.")
            await task_store.add_event(task_id, "task_cancelled", {"reason": "Cancelled during execution."})
            return

        result_text = str(outcome.get("answer") or outcome.get("result") or "")
        outcome_status = outcome.get("status", "completed")
        if outcome_status == "incomplete":
            outcome_status = "partial"
        if outcome_status == "approval_denied":
            outcome_status = "failed"
        if outcome_status == "awaiting_approval":
            await task_store.update_status(task_id, "awaiting_approval")
            raw_res = outcome.get("result")
            approval_req = raw_res.get("approval_request") if isinstance(raw_res, dict) else None
            await task_store.add_event(
                task_id,
                "task_awaiting_approval",
                {"thread_id": task_id, "approval_request": approval_req},
            )
            return
        if outcome_status not in TaskStore.FINAL_STATUSES:
            raise ValueError(f"Gateway returned an unsupported task status: {outcome_status!r}")

        failure_message = outcome.get("error")
        if outcome_status == "failed" and not failure_message:
            failure_message = result_text
        result_saved = await task_store.set_result(
            task_id,
            outcome.get("result", result_text),
            error=failure_message,
            status=outcome_status,
        )
        if not result_saved:
            return
        await task_store.add_message(task_id, "assistant", result_text)
        event_type = (
            "task_completed"
            if outcome_status == "completed"
            else "task_failed"
            if outcome_status in {"failed", "planning_failed"}
            else "task_finished"
        )
        await task_store.add_event(
            task_id,
            event_type,
            {
                "result": result_text,
                "status": outcome_status,
                "intent": outcome.get("intent"),
                "model": outcome.get("model"),
            },
        )
    except Exception as e:
        error_msg = str(e)
        await task_store.set_result(task_id, None, error=error_msg)
        await task_store.add_event(task_id, "task_failed", {"error": error_msg})


    finally:
        _active_plans.discard(task_id)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator:
    """Initialize Arani Gateway components on startup."""
    global llm, orchestrator, gateway
    configure_langsmith(ARANI_ROOT)
    gateway = AraniGatewayHub(approval_callback=api_approval_broker.request)
    orchestrator = None
    llm = None
    try:
        llm = AraniLLM()
        if gateway.config.get("agent", {}).get("runtime") != "pi":
            orchestrator = OrchestratorAgent(
                arani_agent_options={
                    "arani_upgrade_approval_callback": make_arani_upgrade_approval_callback(
                        api_approval_broker.request
                    ),
                },
                risk_approval_callback=api_approval_broker.request,
            )
            gateway = AraniGatewayHub(orchestrator_factory=lambda: orchestrator)
        print("[API] Arani Gateway initialized")
    except Exception as e:
        print(f"[API] Arani LLM unavailable (degraded mode): {e}")
    yield
    for bg in list(_background_tasks):
        bg.cancel()
    print("[API] Shutting down")


app = FastAPI(
    title="Arani Gateway API",
    description="Local-first multi-agent AI gateway backend for Arani CLI & UI",
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(LOCAL_UI_ORIGINS),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
DESKTOP_DIST = ARANI_ROOT / "desktop" / "dist"
if (DESKTOP_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DESKTOP_DIST / "assets"), name="desktop-assets")
    app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def _api_bearer_auth_middleware(request: Request, call_next):
    import hmac, os
    api_token = os.environ.get("ARANI_API_TOKEN", "").strip()
    path = request.url.path
    if api_token and path.startswith("/api/v1/") and path != "/api/v1/health":
        auth = request.headers.get("authorization", "")
        supplied = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not supplied or not hmac.compare_digest(supplied, api_token):
            return JSONResponse({"detail": "Unauthorized: invalid or missing Bearer token."}, status_code=401)
    import time as _time
    t_req = _time.perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        try:
            from Telemetry import record_event as _tel_record
            _tel_record("api", f"{request.method} {path}", status="error", error=str(exc), root=getattr(gateway, "arani_root", None))
        except Exception:
            pass
        raise
    if response.status_code >= 500:
        try:
            from Telemetry import record_event as _tel_record
            _tel_record("api", f"{request.method} {path}", status="failed", error=f"HTTP {response.status_code}", root=getattr(gateway, "arani_root", None))
        except Exception:
            pass
    elif path.startswith("/api/") and (
        request.method != "GET"
        or path.startswith(("/api/v1/desktop/", "/api/v1/second-brain/"))
    ):
        try:
            from Telemetry import record_event as _tel_record
            _tel_record(
                "ui_api",
                f"{request.method} {path}",
                status="ok" if response.status_code < 400 else "failed",
                duration_ms=(_time.perf_counter() - t_req) * 1000.0,
                detail={"status_code": response.status_code},
                root=getattr(gateway, "arani_root", None),
            )
        except Exception:
            pass
    return response


@app.get("/api/v1/telemetry/summary")
async def get_telemetry_summary(days: int = 7):
    from Telemetry import summarize
    return summarize(root=getattr(gateway, "arani_root", None), days=days)


@app.get("/api/v1/approvals")
async def list_pending_approvals():
    return {"approvals": api_approval_broker.list()}


@app.post("/api/v1/approvals/{approval_id}/resolve")
async def resolve_api_approval(approval_id: str, request: Request):
    _check_local_origin(request)
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON.")
    approved = payload.get("approved") if isinstance(payload, dict) else None
    if not isinstance(approved, bool):
        raise HTTPException(status_code=400, detail="The approved field must be a boolean.")
    if not api_approval_broker.resolve(approval_id, approved):
        raise HTTPException(status_code=404, detail="Approval request not found or already resolved.")
    return {"resolved": True, "approved": approved}


@app.get("/api/v1/health", response_model=HealthResponse)
async def health():
    """Check API, live Foundry model, and tiered router availability."""
    router_info = gateway.model_router.get_model_info()
    active_model = getattr(llm, "model_id", None) or router_info.get("current_model")
    return HealthResponse(
        status="healthy",
        model_initialized=llm is not None,
        model=active_model,
        model_name=active_model,
        chat_model=router_info.get("chat_model"),
        task_model=router_info.get("task_model"),
        embedding_model=router_info.get("embedding_model"),
        switching_enabled=bool(router_info.get("switching_enabled", False)),
        version="0.2.0",
    )


@app.post("/api/v1/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, raw_request: Request):
    """Submit a message or task for routed background execution."""
    _check_local_origin(raw_request)
    task_id = await task_store.create(request.prompt)
    _spawn_background(
        execute_task_background(
            task_id,
            request.prompt,
            mode=request.mode,
            conversation_id=request.conversation_id,
        )
    )
    return ChatResponse(task_id=task_id, status="queued")


@app.post("/api/v1/tasks/{task_id}/resume")
async def resume_task_endpoint(task_id: str, raw_request: Request):
    """Resume an interrupted LangGraph task awaiting approval."""
    _check_local_origin(raw_request)
    task = await task_store.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    try:
        payload = await raw_request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON.")
    approved = payload.get("approved") if isinstance(payload, dict) else None
    if not isinstance(approved, bool):
        raise HTTPException(status_code=400, detail="The approved field must be a boolean.")
    try:
        steps = steps_for(task.prompt)
        if steps:
            opened = next((event for event in task.events if event.type == "plan_opened"), None)
            if not opened:
                raise HTTPException(409, "No saved plan context found.")
            if opened.data.get("steps", steps) != steps:
                raise HTTPException(409, "The saved plan has changed. Review and start a new task.")
            if not approved or task_id in _active_plans:
                raise HTTPException(409, "Wait for the worker to stop and explicitly approve resuming.")
            answers, pending = checkpoint(task.events, len(steps))
            if pending is not None and (type(payload.get("retry_step")) is not int or payload["retry_step"] != pending):
                raise HTTPException(409, f"Review possible effects and explicitly authorize retry_step {pending}.")
            if len(answers) == len(steps) or not await task_store.reopen_plan(task_id):
                raise HTTPException(409, "No stopped workflow available to resume.")
            _spawn_background(execute_task_background(task_id, task.prompt, mode="agent", previous=tuple(answers),
                                                       conversation_id=opened.data.get("conversation_id")))
            return {"task_id": task_id, "status": "queued", "next_step": len(answers)+1}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    outcome = await asyncio.to_thread(gateway.resume_task, task_id, approved)
    status = outcome.get("status", "completed")
    if status in TaskStore.FINAL_STATUSES:
        await task_store.set_result(task_id, outcome.get("result"), status=status)
    return outcome


@app.get("/api/v1/observability")
async def observability_status():
    """Report LangSmith, LangGraph, and LangChain integration status."""
    from core.state_graph import AraniStateGraph
    return {
        "langsmith": get_observability_status(ARANI_ROOT),
        "langgraph_available": AraniStateGraph.langgraph_available(),
        "langchain_core_available": True,
    }


@app.get("/api/v1/agents")
async def list_registered_agents():
    """List all registered Arani agents, 3 deep agents, and 45 specialists."""
    from agents.bootstrap import create_agent_registry
    from agents.specialists.catalog import SPECIALIST_SPECS

    meta_by_name = {s.name: s for s in SPECIALIST_SPECS}
    reg = create_agent_registry()
    rows = []
    for a in reg.list_agents():
        spec = meta_by_name.get(a.name)
        rows.append({
            "name": a.name,
            "description": a.description,
            "capabilities": list(a.capabilities),
            "supervisor": spec.supervisor if spec else ("DeepAgent" if "Deep" in a.name else "Core"),
            "domain": spec.domain if spec else "core",
            "allowed_tools": list(spec.allowed_tools) if spec else [],
        })
    return {"agents": rows, "count": len(rows)}


@app.get("/api/v1/governance/status")
async def governance_status():
    """Return governance ledger summary across all Arani agents."""
    from agents.governance_agent import GovernanceDeepAgent
    return GovernanceDeepAgent().get_governance_status()


@app.post("/api/v1/deep-agents/{agent_name}/run")
async def run_deep_agent(agent_name: str, body: dict[str, Any], raw_request: Request):
    """Run one of the three Arani Deep Agents (governance_supervisor, deep_researcher, deep_engineer)."""
    _check_local_origin(raw_request)
    task = str(body.get("task") or "").strip()
    if not task:
        raise HTTPException(status_code=400, detail="task is required")
    from agents.governance_agent import GovernanceDeepAgent
    from agents.deep_research_agent import DeepResearchAgent
    from agents.deep_engineering_agent import DeepEngineeringAgent

    agents = {
        "governance_supervisor": GovernanceDeepAgent,
        "deep_researcher": DeepResearchAgent,
        "deep_engineer": DeepEngineeringAgent,
    }
    cls = agents.get(agent_name)
    if cls is None:
        raise HTTPException(status_code=404, detail=f"Unknown deep agent: {agent_name}")
    ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
    return await asyncio.to_thread(cls().run, task, ctx)


@app.post("/api/v1/native/{session}/notifications")
async def native_notifications(session: str, request: Request):
    """Run only reminders addressed to this native session. Never dispatch other jobs here."""
    import re
    from core.scheduler.engine import SchedulerEngine
    from core.scheduler.store import SchedulerStore
    _check_local_origin(request)
    if not re.fullmatch(r"native-[0-9]{1,20}-[0-9]{1,20}", session):
        raise HTTPException(400, "Invalid desktop session")
    def collect():
        db = ARANI_ROOT / "data" / "arani_scheduler.db"
        if not db.exists():
            return []
        store = SchedulerStore(db)
        SchedulerEngine(store, None).run_pending(reminder_target=session)
        return store.native_notices(session)
    return {"notifications": await asyncio.to_thread(collect)}


@app.post("/api/v1/tasks/{task_id}/steer")
async def steer_task(task_id: str, request: Request):
    from queue import Full
    _check_local_origin(request)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    text = body.get("instruction") if isinstance(body, dict) else None
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 2000:
        raise HTTPException(400, "Provide 1 to 2000 characters")
    task = await task_store.get(task_id)
    signal = task_store.get_cancel_event(task_id)
    if not task or not signal or signal.is_set() or task.status not in {"queued", "planning", "running"}:
        raise HTTPException(409, "Task is not accepting instructions")
    try:
        signal.instructions.put_nowait(text.strip())
    except Full:
        raise HTTPException(409, "Instruction queue full")
    await task_store.add_message(task_id, "user", text.strip())
    return {"queued": True}


@app.post("/api/v1/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, raw_request: Request):
    """Cooperatively cancel a queued or running task."""
    _check_local_origin(raw_request)
    task = await task_store.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    cancelled = await task_store.request_cancel(task_id)
    return {"task_id": task_id, "cancelled": cancelled, "status": (await task_store.get(task_id)).status}


@app.get("/api/v1/tasks/{task_id}", response_model=TaskResponse)
async def get_task(task_id: str):
    """Get task state and execution history."""
    task = await task_store.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task.to_response()


@app.get("/api/v1/tasks/{task_id}/events")
async def event_page(task_id: str, after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)):
    task = await task_store.get(task_id)
    if task is None:
        raise HTTPException(404, "Task not found")
    page = task.events[after:after + limit]
    return {"events": page, "next_cursor": after + len(page)}


@app.get("/api/v1/artifacts/{artifact_id}")
async def download_artifact(artifact_id: str):
    artifact = task_store.persistence.get_artifact(artifact_id) if task_store.persistence else None
    if not artifact:
        raise HTTPException(404, "Artifact not found")
    root = Path(gateway.config.get("workspace", {}).get("root") or ARANI_ROOT / "workspace/projects").resolve()
    target = (root / artifact["path"]).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise HTTPException(403, "Artifact outside workspace or missing")
    return FileResponse(target, filename=target.name)


@app.get("/api/v1/tasks", response_model=TaskListResponse)
async def list_tasks(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    """List all tasks with pagination."""
    tasks, total = await task_store.list_tasks(limit=limit, offset=offset)
    return TaskListResponse(
        tasks=[t.to_response() for t in tasks],
        total=total,
        limit=limit,
        offset=offset,
    )


async def event_stream(task_id: str) -> AsyncGenerator[str, None]:
    """Stream valid JSON events for a task via Server-Sent Events."""
    queue = await task_store.subscribe(task_id)
    try:
        task = await task_store.get(task_id)
        if task:
            initial = json.dumps({"type": "task_state", "status": task.status, "task_id": task_id})
            yield f"data: {initial}\n\n"
            if task.status in TaskStore.TERMINAL_STATUSES:
                return

        while True:
            event = await asyncio.wait_for(queue.get(), timeout=30.0)
            yield f"data: {json.dumps(event)}\n\n"
            if event.get("type") in {"task_completed", "task_finished", "task_failed", "task_cancelled"}:
                break
    except asyncio.TimeoutError:
        pass
    finally:
        await task_store.unsubscribe(task_id, queue)


@app.get("/api/v1/events/{task_id}")
async def events(task_id: str):
    """Stream task execution events (Server-Sent Events)."""
    task = await task_store.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    return StreamingResponse(
        event_stream(task_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/v1/models")
async def models():
    """List live Foundry Local models alongside configured Arani tiers."""
    router_info = gateway.model_router.get_model_info()
    discovered: list[str] = []
    if llm is not None:
        try:
            discovered = llm.list_available_models()
        except Exception:
            discovered = []

    if not discovered:
        configured = [
            m for m in (router_info.get("chat_model"), router_info.get("task_model"), router_info.get("embedding_model"))
            if m
        ]
        discovered = list(dict.fromkeys(configured)) or ["qwen2.5-coder-3b-instruct-generic-gpu:2"]

    items = [
        {
            "name": model_id,
            "type": "embedding" if "embedding" in model_id.lower() else "text",
            "local": True,
            "context_tokens": getattr(llm, "context_capacity", None) if getattr(llm, "model_id", None) == model_id else None,
            "role": (
                "chat" if model_id == router_info.get("chat_model")
                else "task" if model_id == router_info.get("task_model")
                else "embedding" if model_id == router_info.get("embedding_model")
                else "available"
            ),
        }
        for model_id in discovered
    ]
    return {"models": items, "router": router_info}


@app.get("/api/v1/gateway/status")
async def gateway_status():
    """Expose unified AraniGatewayHub status."""
    return gateway.status_snapshot()


@app.get("/api/v1/codex")
async def get_codex():
    """Read local Arani Codex triad (SOUL.md, USER.md, MEMORY.md)."""
    store = AraniProfileStore(Path(gateway.arani_root) / "memory")
    return {"codex": store.read_all()}


@app.get("/api/v1/constraints")
async def list_response_constraints():
    """List response constraints the user explicitly saved across conversations."""
    return {"constraints": gateway.list_no_repeat_constraints()}


@app.post("/api/v1/constraints")
async def save_response_constraint(body: dict, raw_request: Request):
    """Explicitly save a non-sensitive response constraint across conversations."""
    _check_local_origin(raw_request)
    try:
        return gateway.save_no_repeat_constraint(body.get("content"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/v1/constraints/{constraint_id}")
async def delete_response_constraint(constraint_id: int, raw_request: Request):
    """Remove a previously saved response constraint."""
    _check_local_origin(raw_request)
    if not gateway.remove_no_repeat_constraint(constraint_id):
        raise HTTPException(status_code=404, detail="Saved response constraint not found.")
    return {"deleted": True, "id": constraint_id}


@app.post("/api/v1/codex")
async def update_codex(body: CodexUpdateRequest, raw_request: Request):
    """Update one of the local Arani Codex markdown files."""
    _check_local_origin(raw_request)
    store = AraniProfileStore(Path(gateway.arani_root) / "memory")
    try:
        updated = store.write(body.kind, body.content)
        return {"kind": body.kind, "content": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/recall")
async def recall(q: str = Query(..., min_length=1), limit: int = Query(8, ge=1, le=20)):
    """Run hybrid Arani Recall (FTS5 BM25 + semantic/trigram + Codex notes)."""
    mgr = MemoryManager(db_path=Path(gateway.arani_root) / "memory" / "arani_memory.db")
    return mgr.hybrid_recall(q, limit=limit)


@app.get("/api/v1/triggers")
async def list_triggers():
    return {"triggers": gateway.list_triggers()}


@app.get("/api/v1/plugins")
async def list_plugins():
    from integrations.plugins.manager import PluginManager, catalog_snapshot
    pm = PluginManager(ARANI_ROOT / "plugins", ARANI_ROOT / "data/arani_plugins.json")
    return {**await asyncio.to_thread(catalog_snapshot, pm, ARANI_ROOT), "slots": pm.get_slots()}


@app.get("/api/v1/plugins/registry")
async def search_plugin_registry(q: str = ""):
    from integrations.plugins.manager import PluginManager
    pm = PluginManager()
    allow_net = bool(((getattr(gateway, "config", None) or {}).get("security") or {}).get("allow_network", False))
    return {"plugins": pm.search_registry(q, allow_network=allow_net)}


@app.post("/api/v1/plugins/slot")
async def set_plugin_slot(body: dict, raw_request: Request):
    _check_local_origin(raw_request)
    from integrations.plugins.manager import PluginManager
    try:
        slots = PluginManager().set_slot(body.get("slot", ""), body.get("plugin_id"))
        return {"slots": slots}
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/plugins/create")
async def create_plugin_from_api(body: dict, raw_request: Request):
    _check_local_origin(raw_request)
    from integrations.plugins.manager import PluginManager
    try:
        return PluginManager().create_chat_plugin(
            str(body.get("plugin_id", "")),
            str(body.get("description", "Custom Arani plugin")),
            tool_name=body.get("tool_name"),
            python_body=body.get("python_body"),
            kind=str(body.get("kind", "general")),
            approved=bool(body.get("approved", False)),
        )
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/plugins/{plugin_id}")
async def toggle_plugin(plugin_id: str, request: Request):
    _check_local_origin(request)
    from integrations.plugins.manager import PluginManager
    try:
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("enabled"), bool):
            raise ValueError("Expected a boolean enabled flag.")
        manager = PluginManager(ARANI_ROOT / "plugins", ARANI_ROOT / "data/arani_plugins.json")
        manager.set_enabled(plugin_id, body["enabled"])
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return await list_plugins()


@app.post("/api/v1/triggers")
async def register_trigger(body: TriggerRegisterRequest, raw_request: Request):
    _check_local_origin(raw_request)
    try:
        rule = gateway.register_trigger(body.topic, body.action, body.template)
        return {"rule_id": rule.rule_id, "topic": rule.topic, "action": rule.action}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/triggers/fire")
async def fire_trigger(body: TriggerFireRequest, raw_request: Request):
    _check_local_origin(raw_request)
    return gateway.fire_trigger(body.source, body.topic, body.payload)


@app.post("/api/v1/webhooks/gmail")
async def gmail_pubsub_webhook(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        decoded = parse_gmail_pubsub_payload(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return gateway.fire_trigger("gmail", "gmail.pubsub", decoded)


@app.post("/api/v1/webhooks/{source}")
async def generic_webhook(source: str, body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    topic = str(body.get("topic") or raw_request.headers.get("x-event-type") or f"{source}.webhook").strip()
    return gateway.fire_trigger(source, topic, body)


channel_registry = ChannelRegistry(
    allow_network=bool(((getattr(gateway, "config", None) or {}).get("security") or {}).get("allow_network", False)),
    pairing_store_path=Path(getattr(gateway, "arani_root", Path("."))) / "data" / "channel_pairing.json",
)


@app.get("/api/v1/channels")
async def list_channels():
    return {"channels": channel_registry.list_channels()}


@app.get("/api/v1/doctor")
async def arani_doctor():
    """Return Arani readiness & security posture diagnostics (models, channels, sandbox, memory)."""
    from core.gateway import collect_doctor_report

    return collect_doctor_report(
        arani_root=getattr(gateway, "arani_root", None),
        config=getattr(gateway, "config", None),
        channel_registry=channel_registry,
    )


@app.get("/api/v1/desktop/capture")
async def desktop_capture():
    """Capture current desktop screen and active window metadata for Skydive floating overlay."""
    from tools.advanced_desktop_tools import WindowManager
    from tools.desktop_tools import ScreenshotCapture

    cap = await asyncio.to_thread(ScreenshotCapture().capture)
    if not cap.get("success"):
        raise HTTPException(status_code=503, detail=cap.get("error", "Screen capture unavailable."))
    b64 = cap.get("image_base64") or cap.get("base64")
    if not b64:
        raise HTTPException(status_code=503, detail="Screen capture returned no image data.")
    dims = cap.get("dimensions") or (cap.get("width"), cap.get("height"))
    width = dims[0] if isinstance(dims, (list, tuple)) and len(dims) >= 1 else cap.get("width")
    height = dims[1] if isinstance(dims, (list, tuple)) and len(dims) >= 2 else cap.get("height")
    win = await asyncio.to_thread(WindowManager().get_active_window)
    return {
        "image_base64": b64,
        "width": width,
        "height": height,
        "active_window": (win.get("title") or win.get("window_title") or "") if isinstance(win, dict) else "",
    }


@app.post("/api/v1/desktop/annotate")
async def desktop_annotate(body: dict[str, Any], raw_request: Request):
    """Draw a visual target crosshair at (x, y) on the captured screen for click approval."""
    _check_local_origin(raw_request)
    from tools.desktop_tools import annotate_screen_target

    try:
        x = int(body.get("x", 0))
        y = int(body.get("y", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="x and y must be integers.")
    res = await asyncio.to_thread(
        annotate_screen_target,
        x,
        y,
        str(body.get("label") or ""),
        body.get("image_base64"),
    )
    if not res.get("success"):
        raise HTTPException(status_code=503, detail=res.get("error", "Annotation failed."))
    return res


@app.post("/api/v1/desktop/draw")
async def desktop_draw(body: dict[str, Any], raw_request: Request):
    """Validate structured Skydive overlay marks (no eval or model-written code)."""
    _check_local_origin(raw_request)
    from core.draw_schema import validate_draw_payload

    ok, errors, normalized = validate_draw_payload(body)
    if not ok:
        raise HTTPException(status_code=400, detail={"errors": errors})
    return {"success": True, "payload": normalized}


@app.post("/api/v1/desktop/describe-marks")
async def desktop_describe_marks(body: dict[str, Any], raw_request: Request):
    """Classify user-drawn pen strokes and return a natural-language hint for the model."""
    _check_local_origin(raw_request)
    from core.marks import describe_marks, shape_of

    strokes = body.get("strokes") or []
    rect = body.get("rect") or [0, 0, 1, 1]
    if not isinstance(strokes, list) or not isinstance(rect, list) or len(rect) != 4:
        raise HTTPException(status_code=400, detail="Expected strokes (list) and rect ([x, y, w, h]).")
    shapes = [shape_of(s) for s in strokes[:8] if isinstance(s, list) and s]
    return {"success": True, "description": describe_marks(strokes, rect), "shapes": shapes}


@app.get("/api/v1/second-brain/status")
async def second_brain_status():
    """Report resolved Second Brain vault folders, rules file, and skill count."""
    import yaml
    from memory.second_brain import DEFAULT_CONFIG_PATH, discover_brain_skills, resolve_brain, rules_of

    cfg_path = DEFAULT_CONFIG_PATH
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    sb = (cfg or {}).get("second_brain") if isinstance(cfg, dict) else {}
    enabled = bool(isinstance(sb, dict) and sb.get("enabled"))
    brain = resolve_brain(sb) if enabled else None
    rules = rules_of(brain["root"]) if brain else None
    skills = discover_brain_skills(sb) if brain else []
    return {
        "enabled": enabled,
        "configured": bool(brain),
        "locations": brain,
        "rules_file": rules["file"] if rules else None,
        "skill_count": len(skills),
    }


@app.post("/api/v1/second-brain/sync")
async def second_brain_sync(raw_request: Request):
    """Incrementally index Second Brain markdown/text notes into SQLite FTS5."""
    _check_local_origin(raw_request)
    import yaml
    from memory.second_brain import DEFAULT_CONFIG_PATH, index_second_brain

    cfg_path = DEFAULT_CONFIG_PATH
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    sb = (cfg or {}).get("second_brain") if isinstance(cfg, dict) else {}
    if not isinstance(sb, dict) or not sb.get("enabled"):
        raise HTTPException(status_code=400, detail="Second brain is disabled in config.yaml.")
    res = await asyncio.to_thread(index_second_brain, sb)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Sync failed."))
    return res


@app.get("/api/v1/second-brain/search")
async def second_brain_search_api(q: str, limit: int = 8):
    """Search indexed Second Brain notes with file citations."""
    from memory.second_brain import search_second_brain

    return {"query": q, "hits": search_second_brain(q, limit=limit)}


_remote_sessions: dict[str, dict[str, Any]] = {}


def _prune_remote_sessions() -> None:
    import time

    now = time.time()
    for sid in [k for k, v in _remote_sessions.items() if v["expires_at"] <= now]:
        _remote_sessions.pop(sid, None)


def _private_lan_ip() -> str:
    import socket

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return str(s.getsockname()[0])
    except Exception:
        return "127.0.0.1"


def _optional_qr_svg(data: str) -> str | None:
    try:
        import io
        import segno
        buf = io.BytesIO()
        segno.make(data, micro=False).save(buf, kind="svg", scale=4, border=1, xmldecl=False)
        return buf.getvalue().decode("utf-8")
    except Exception:
        return None


@app.get("/api/v1/remote/sessions")
async def api_remote_sessions():
    """List active remote pairing sessions (never exposes tokens)."""
    import time

    _prune_remote_sessions()
    now = time.time()
    return {
        "sessions": [
            {
                "id": s["id"],
                "label": s["label"],
                "created_at": s["created_at"],
                "expires_at": s["expires_at"],
                "expires_in_seconds": max(0, int(s["expires_at"] - now)),
            }
            for s in _remote_sessions.values()
        ]
    }


@app.post("/api/v1/remote/pair")
async def api_remote_pair(body: dict[str, Any], raw_request: Request):
    """Create a time-limited remote HUD pairing session (local-origin guarded)."""
    import secrets
    import time
    from integrations.phone_sync import build_pairing_url

    _check_local_origin(raw_request)
    _prune_remote_sessions()
    ttl = max(300, min(int(body.get("ttl_seconds") or 3600), 86400))
    label = str(body.get("label") or "Mobile device").strip()[:60] or "Mobile device"
    port = max(1, min(int(body.get("port") or 8768), 65535))
    import ipaddress
    import re
    host = str(body.get("host") or _private_lan_ip()).strip()
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host):
            raise HTTPException(status_code=400, detail="Invalid host for pairing URL.")
    token = secrets.token_urlsafe(32)
    sid = secrets.token_hex(8)
    now = time.time()
    expires_at = now + ttl
    _remote_sessions[sid] = {
        "id": sid,
        "label": label,
        "token": token,
        "created_at": now,
        "expires_at": expires_at,
    }
    url = build_pairing_url(host, port, token, scheme="https")
    return {
        "id": sid,
        "label": label,
        "pairing_url": url,
        "expires_at": expires_at,
        "expires_in_seconds": ttl,
        "qr_svg": _optional_qr_svg(url),
    }


@app.delete("/api/v1/remote/sessions/{session_id}")
async def api_remote_revoke(session_id: str, raw_request: Request):
    """Revoke an active remote pairing session immediately."""
    _check_local_origin(raw_request)
    _prune_remote_sessions()
    if _remote_sessions.pop(session_id, None) is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"revoked": True, "id": session_id}


@app.get("/api/v1/webcam/status")
async def api_webcam_status():
    """Report webcam readiness (fail-closed unless security.allow_webcam is true)."""
    from importlib.util import find_spec

    cfg = getattr(gateway, "config", None) or {}
    allowed = bool((cfg.get("security") or {}).get("allow_webcam", False))
    has_cv2 = find_spec("cv2") is not None
    return {"available": has_cv2, "allowed": allowed, "enabled": allowed and has_cv2}


@app.post("/api/v1/webcam/capture")
async def api_webcam_capture(body: dict[str, Any], raw_request: Request):
    """Capture one single webcam frame on explicit consent or allow_webcam=true (never saved to disk)."""
    _check_local_origin(raw_request)
    cfg = getattr(gateway, "config", None) or {}
    allowed = bool((cfg.get("security") or {}).get("allow_webcam", False))
    consent = bool(body.get("consent", False))
    if not allowed and not consent:
        raise HTTPException(
            status_code=403,
            detail="Webcam capture disabled. Enable security.allow_webcam: true or pass consent: true.",
        )

    device_index = max(0, min(int(body.get("device_index") or 0), 8))

    def _grab_one() -> dict[str, Any]:
        import base64
        try:
            import cv2
        except ImportError as exc:
            raise RuntimeError("opencv-python (cv2) is not installed.") from exc

        cap = cv2.VideoCapture(device_index)
        try:
            if not cap.isOpened():
                raise RuntimeError("Could not open webcam device.")
            ok, frame = cap.read()
            if not ok or frame is None:
                raise RuntimeError("Failed to read webcam frame.")
            enc_ok, buf = cv2.imencode(".png", frame)
            if not enc_ok:
                raise RuntimeError("Failed to encode webcam frame.")
            h, w = frame.shape[:2]
            return {
                "ok": True,
                "mime_type": "image/png",
                "width": int(w),
                "height": int(h),
                "image_base64": base64.b64encode(buf.tobytes()).decode("ascii"),
            }
        finally:
            cap.release()

    try:
        return await asyncio.to_thread(_grab_one)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/system/wifi")
async def api_wifi_status():
    """Read Windows Wi-Fi interface state, SSID, and signal strength."""
    from tools.desktop_actions import wifi_status

    return await asyncio.to_thread(wifi_status)


@app.post("/api/v1/system/wifi")
async def api_wifi_set(body: dict[str, Any], raw_request: Request):
    """Enable or disable the Windows Wi-Fi adapter (local-origin guarded)."""
    _check_local_origin(raw_request)
    from tools.desktop_actions import setting

    desired = str(body.get("state") or "").strip().lower()
    if desired not in ("on", "off"):
        raise HTTPException(status_code=400, detail="state must be 'on' or 'off'.")
    try:
        after = await asyncio.to_thread(setting, "wifi", desired)
        return {"ok": True, "state": after}
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/speech/status")
async def api_speech_status():
    from tools.speech import speech_status
    return speech_status(getattr(gateway, "config", None))


@app.post("/api/v1/speech/speak")
async def api_speech_speak(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    from tools.speech import speak_text
    raw_rate = body.get("rate")
    res = await asyncio.to_thread(
        speak_text,
        str(body.get("text") or ""),
        play_local=bool(body.get("play_local", False)),
        rate=None if raw_rate is None else int(raw_rate),
        config=getattr(gateway, "config", None),
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Speech synthesis failed."))
    return res


@app.post("/api/v1/speech/transcribe")
async def api_speech_transcribe(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    import base64
    from tools.speech import listen_microphone, transcribe_wav_bytes

    b64 = body.get("audio_base64")
    if b64:
        try:
            raw = base64.b64decode(str(b64))
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid base64 audio payload.")
        res = await asyncio.to_thread(
            transcribe_wav_bytes,
            raw,
            language=body.get("language"),
            config=getattr(gateway, "config", None),
        )
    else:
        res = await asyncio.to_thread(listen_microphone, timeout_seconds=int(body.get("timeout_seconds") or 6))
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Speech transcription failed."))
    return res


@app.websocket("/api/v1/speech/stream")
async def speech_stream_websocket(websocket: WebSocket):
    """Real-time local speech stream: 16 kHz PCM16 -> EnergyVAD -> STT -> stop/wake/fragment gating."""
    import base64
    import hmac
    from tools.audio_vad import EnergyVAD, SpeechFragments, is_stop
    from tools.speech import pcm16_to_wav_bytes, speak_text, transcribe_wav_bytes
    from tools.wake_word import WakeWord

    if websocket.headers.get("origin") and websocket.headers["origin"] not in LOCAL_UI_ORIGINS:
        await websocket.close(code=1008)
        return
    api_token = os.environ.get("ARANI_API_TOKEN", "").strip()
    if api_token:
        auth = websocket.headers.get("authorization", "")
        supplied = (auth[7:].strip() if auth.lower().startswith("bearer ") else "") or websocket.query_params.get("token", "")
        if not supplied or not hmac.compare_digest(supplied, api_token):
            await websocket.close(code=1008)
            return

    await websocket.accept()
    vad = EnergyVAD(rate=16000)
    fragments = SpeechFragments()
    wake = WakeWord()
    require_wake = websocket.query_params.get("require_wake", "").lower() in {"1", "true", "yes"}
    wake_param = websocket.query_params.get("wake_word")
    if wake_param:
        wake.set_name(wake_param)
    language = websocket.query_params.get("language") or "en-US"

    await websocket.send_json({
        "type": "state",
        "state": "listening",
        "require_wake": require_wake,
        "wake_word": wake.name,
    })

    async def _handle_utterance(pcm: bytes) -> None:
        await websocket.send_json({"type": "state", "state": "transcribing"})
        wav = pcm16_to_wav_bytes(pcm, rate=vad.rate)
        res = await asyncio.to_thread(
            transcribe_wav_bytes,
            wav,
            language=language,
            config=getattr(gateway, "config", None),
        )
        if not res.get("success"):
            await websocket.send_json({"type": "error", "message": str(res.get("error") or "STT failed")})
            await websocket.send_json({"type": "state", "state": "listening"})
            return
        text = str(res.get("text") or "").strip()
        if not text:
            await websocket.send_json({"type": "state", "state": "listening"})
            return
        if is_stop(text):
            await websocket.send_json({"type": "interrupted"})
            await websocket.send_json({"type": "stop_command", "text": text})
            await websocket.send_json({"type": "state", "state": "listening"})
            return
        stitched = fragments(text)
        if not stitched:
            await websocket.send_json({"type": "partial", "text": fragments.pending})
            await websocket.send_json({"type": "state", "state": "listening"})
            return
        wake_triggered = False
        out_text = stitched
        if require_wake:
            rest = wake.match_rest(stitched)
            if rest is None:
                await websocket.send_json({"type": "ignored", "reason": "no_wake_word", "text": stitched})
                await websocket.send_json({"type": "state", "state": "listening"})
                return
            wake_triggered = True
            out_text = rest
        await websocket.send_json({
            "type": "transcript",
            "text": out_text,
            "backend": res.get("backend"),
            "wake_triggered": wake_triggered,
        })
        await websocket.send_json({"type": "state", "state": "listening"})

    try:
        while True:
            msg = await websocket.receive_json()
            mtype = str(msg.get("type") or "")
            if mtype == "stop":
                for ev in vad.flush():
                    if ev.kind == "end" and ev.pcm:
                        await _handle_utterance(ev.pcm)
                break
            if mtype == "config":
                if "require_wake" in msg:
                    require_wake = bool(msg["require_wake"])
                if "language" in msg and msg["language"]:
                    language = str(msg["language"])[:16]
                if "wake_word" in msg:
                    if not wake.set_name(msg["wake_word"]):
                        await websocket.send_json({"type": "error", "message": "Invalid wake word."})
                        continue
                await websocket.send_json({
                    "type": "state",
                    "state": "listening",
                    "require_wake": require_wake,
                    "wake_word": wake.name,
                })
            elif mtype == "audio" and msg.get("data"):
                try:
                    pcm = base64.b64decode(msg["data"])
                except Exception:
                    continue
                if len(pcm) > 256_000:
                    continue
                for ev in vad.feed(pcm):
                    if ev.kind == "start":
                        await websocket.send_json({"type": "state", "state": "speech"})
                    elif ev.kind == "end" and ev.pcm:
                        await _handle_utterance(ev.pcm)
            elif mtype == "flush":
                for ev in vad.flush():
                    if ev.kind == "end" and ev.pcm:
                        await _handle_utterance(ev.pcm)
            elif mtype == "speak" and msg.get("text"):
                await websocket.send_json({"type": "state", "state": "speaking"})
                res = await asyncio.to_thread(
                    speak_text,
                    str(msg["text"]),
                    play_local=False,
                    config=getattr(gateway, "config", None),
                )
                if res.get("success") and res.get("audio_base64"):
                    await websocket.send_json({
                        "type": "audio",
                        "data": res["audio_base64"],
                        "mime_type": res.get("mime_type", "audio/wav"),
                    })
                else:
                    await websocket.send_json({"type": "error", "message": str(res.get("error") or "TTS failed")})
                await websocket.send_json({"type": "state", "state": "listening"})
    except WebSocketDisconnect:
        pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass


def _knowledge_store():
    from memory.knowledge import KnowledgeStore

    root = Path(getattr(gateway, "arani_root", Path(".")))
    cfg = getattr(gateway, "config", None) or {}
    workspace_root = Path((cfg.get("workspace") or {}).get("root") or (root / "workspace" / "projects"))
    model_cfg = cfg.get("model") or {}
    return KnowledgeStore(
        root / "data" / "arani_knowledge.db",
        workspace_root,
        embedding_model=str(model_cfg.get("embedding_model") or "").strip(),
        model_url=str(model_cfg.get("base_url") or "http://127.0.0.1:64733/v1").strip(),
    )


@app.get("/api/v1/knowledge/status")
async def api_knowledge_status():
    store = _knowledge_store()
    docs = store.list_documents(limit=100)
    return {
        "document_count": len(docs),
        "embedding_model": store.embedding_model or None,
        "search_mode": "hybrid" if store.embedding_model else "keyword",
    }


@app.get("/api/v1/knowledge/documents")
async def api_knowledge_documents(limit: int = 50, offset: int = 0, collection: str | None = None):
    return {"documents": _knowledge_store().list_documents(limit=limit, offset=offset, collection=collection)}


@app.post("/api/v1/knowledge/index")
async def api_knowledge_index(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        doc = _knowledge_store().index_file(
            str(body.get("path", "")),
            collection=str(body.get("collection") or "default"),
        )
        return {"document": doc}
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/knowledge/search")
async def api_knowledge_search(
    q: str = "",
    limit: int = 10,
    mode: str = "hybrid",
    collection: str | None = None,
):
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query parameter 'q' is required.")
    try:
        hits = _knowledge_store().search(q, limit=limit, collection=collection, mode=mode)
        return {"results": hits, "mode": mode}
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/v1/knowledge/documents/{document_id}")
async def api_knowledge_delete(document_id: str, raw_request: Request):
    _check_local_origin(raw_request)
    return {"deleted": _knowledge_store().delete_document(document_id)}


def _crm_store():
    from core.crm.store import CRMStore
    root = Path(getattr(gateway, "arani_root", Path(".")))
    return CRMStore(root / "data" / "arani_crm.db")


@app.get("/api/v1/crm/contacts")
async def crm_list_contacts(limit: int = 50):
    return {"contacts": _crm_store().list_contacts(limit=limit)}


@app.post("/api/v1/crm/contacts")
async def crm_upsert_contact_api(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        contact = _crm_store().upsert_contact(
            name=body.get("name", ""),
            contact_id=body.get("contact_id"),
            email=body.get("email"),
            phone=body.get("phone"),
            company=body.get("company"),
            role=body.get("role"),
            channel=body.get("channel"),
            handle=body.get("handle"),
            source=body.get("source"),
            tags=body.get("tags"),
            notes=body.get("notes"),
        )
        return {"contact": contact}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/crm/deals")
async def crm_list_deals(stage: str | None = None, limit: int = 100):
    return {"deals": _crm_store().list_deals(stage=stage, limit=limit)}


@app.post("/api/v1/crm/deals")
async def crm_upsert_deal_api(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        deal = _crm_store().upsert_deal(
            title=body.get("title", ""),
            contact_id=body.get("contact_id", ""),
            deal_id=body.get("deal_id"),
            stage=body.get("stage", "lead"),
            value=float(body.get("value") or 0.0),
            currency=body.get("currency", "INR"),
            next_follow_up_at=body.get("next_follow_up_at"),
            owner_note=body.get("owner_note"),
        )
        return {"deal": deal}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/crm/activities")
async def crm_list_activities(contact_id: str | None = None, deal_id: str | None = None, limit: int = 30):
    return {"activities": _crm_store().list_activities(contact_id=contact_id, deal_id=deal_id, limit=limit)}


@app.post("/api/v1/crm/activities")
async def crm_log_activity_api(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        act = _crm_store().log_activity(
            contact_id=body.get("contact_id", ""),
            summary=body.get("summary", ""),
            kind=body.get("kind", "note"),
            direction=body.get("direction", "outbound"),
            deal_id=body.get("deal_id", ""),
        )
        return {"activity": act}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/crm/pipeline")
async def crm_pipeline():
    return _crm_store().pipeline_summary()


@app.get("/api/v1/crm/search")
async def crm_search_api(q: str = "", limit: int = 10):
    return {"results": _crm_store().search(query=q, limit=limit)}


@app.post("/api/v1/crm/notion/sync")
async def crm_notion_sync_api(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    from core.crm.notion_sync import sync_crm_with_notion

    allow_net = bool(((getattr(gateway, "config", None) or {}).get("security") or {}).get("allow_network", False))
    res = await asyncio.to_thread(
        sync_crm_with_notion,
        _crm_store(),
        allow_network=allow_net,
        direction=str(body.get("direction") or "both"),
        database_id=str(body.get("database_id") or ""),
    )
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Notion sync failed."))
    return res


def _admin_tracker():
    from core.admin_tracker import AdminTracker
    return AdminTracker(Path(getattr(gateway, "arani_root", Path("."))) / "data" / "arani_admin.db")


@app.get("/api/v1/admin/items")
async def list_admin_items(kind: str | None = None, status: str | None = None, limit: int = 50):
    return {"items": _admin_tracker().list_items(kind=kind, status=status, limit=limit)}


@app.post("/api/v1/admin/items")
async def upsert_admin_item(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        item = _admin_tracker().upsert_item(
            kind=str(body.get("kind") or "bill"),
            title=str(body.get("title") or ""),
            details=str(body.get("details") or ""),
            due_at=str(body.get("due_at") or ""),
            check_interval=str(body.get("check_interval") or ""),
            status=str(body.get("status") or "needs_attention"),
            progress=str(body.get("progress") or ""),
            item_id=str(body["item_id"]) if body.get("item_id") else None,
        )
        return {"item": item}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/admin/items/{item_id}/done")
async def mark_admin_item_done(item_id: str, raw_request: Request):
    _check_local_origin(raw_request)
    try:
        return {"item": _admin_tracker().mark_done(item_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.delete("/api/v1/admin/items/{item_id}")
async def delete_admin_item(item_id: str, raw_request: Request):
    _check_local_origin(raw_request)
    return {"deleted": _admin_tracker().delete_item(item_id)}


@app.get("/api/v1/integrations/catalog")
async def get_integrations_catalog():
    from core.env_setup import connector_catalog_status
    return {"connectors": connector_catalog_status()}


@app.post("/api/v1/integrations/sync")
async def sync_integrations_api(body: dict[str, Any], raw_request: Request):
    """Run unified sync across all configured connectors and log outcomes to Telemetry/."""
    _check_local_origin(raw_request)
    from core.connector_sync import sync_all_connectors

    allow_net = bool(((getattr(gateway, "config", None) or {}).get("security") or {}).get("allow_network", False))
    return await asyncio.to_thread(
        sync_all_connectors,
        Path(getattr(gateway, "arani_root", Path("."))),
        allow_network=allow_net,
        direction=str(body.get("direction") or "both"),
        notion_database_id=str(body.get("notion_database_id") or ""),
    )


@app.post("/api/v1/integrations/oauth/start")
async def start_oauth_connect_api(body: dict[str, Any], raw_request: Request):
    """Start RFC 8252 browser OAuth 2.0 + PKCE login for Gmail, Google, Calendar, GitHub, or Notion."""
    _check_local_origin(raw_request)
    from core.oauth_connect import start_browser_oauth

    service = str(body.get("service") or "").strip().lower()
    if not service:
        raise HTTPException(status_code=400, detail="service is required.")
    return await asyncio.to_thread(
        start_browser_oauth,
        service,
        Path(getattr(gateway, "arani_root", Path("."))),
        client_id=str(body.get("client_id") or ""),
        client_secret=str(body.get("client_secret") or ""),
        open_browser=bool(body.get("open_browser", True)),
    )


@app.post("/api/v1/integrations/connect")
async def connect_integration_env(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    from core.env_setup import connector_catalog_status, save_env_var

    env_vars = body.get("env_vars")
    if not isinstance(env_vars, dict) or not env_vars:
        raise HTTPException(status_code=400, detail="env_vars object is required.")
    root = Path(getattr(gateway, "arani_root", Path(".")))
    saved: list[str] = []
    for raw_key, raw_val in env_vars.items():
        val = str(raw_val or "").strip()
        if not val:
            continue
        try:
            save_env_var(root, str(raw_key), val)
            saved.append(str(raw_key).strip())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True, "saved_keys": saved, "connectors": connector_catalog_status()}


@app.post("/api/v1/channels/{channel}/webhook")
async def channel_webhook(channel: str, body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        return await asyncio.to_thread(channel_registry.handle_webhook, channel, body, gateway)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/v1/channels/pairing/approve")
async def approve_channel_pairing(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    approved = channel_registry.pairing_store.approve_code(str(body.get("code", "")))
    if approved is None:
        raise HTTPException(status_code=404, detail="Invalid or expired pairing code.")
    ch, sid = approved
    return {"status": "approved", "channel": ch, "sender_id": sid}


@app.get("/api/v1/nodes")
async def list_device_nodes():
    return {"nodes": gateway.list_nodes()}


@app.post("/api/v1/nodes/register")
async def register_device_node(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    try:
        node = gateway.register_node(
            body.get("node_id", ""),
            body.get("platform", ""),
            body.get("capabilities") or [],
        )
        return {"status": "registered", "node": node}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/nodes/pair/code")
async def issue_device_pairing_code(raw_request: Request):
    _check_local_origin(raw_request)
    return gateway.issue_node_pairing_code()


@app.post("/api/v1/nodes/pair")
async def pair_device_node(body: dict[str, Any]):
    try:
        node = gateway.pair_node(
            body.get("node_id", ""),
            body.get("platform", ""),
            body.get("capabilities") or [],
            body.get("pairing_code", ""),
        )
        return {"status": "paired", "node": node}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/nodes/invoke")
async def invoke_device_node(body: dict[str, Any], raw_request: Request):
    node_id = str(body.get("node_id", "")).strip()
    token = raw_request.headers.get("x-device-token", "") or str(body.get("device_token", ""))
    if not gateway.verify_node_token(node_id, token):
        raise HTTPException(status_code=403, detail="Invalid or missing device_token.")
    try:
        return gateway.invoke_node(
            node_id,
            body.get("command", ""),
            approved=bool(body.get("approved", False)),
            payload=body.get("payload") or {},
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/tunnels/status")
async def get_tunnels_status():
    from core.sandbox.docker_backend import build_tailscale_serve_command, tailscale_status
    ts = tailscale_status()
    return {
        "tailscale": ts,
        "recommended_tailscale_serve": build_tailscale_serve_command(8765),
    }


@app.get("/api/v1/ws/schema")
async def get_websocket_schema():
    return ws_json_schema()


@app.get("/api/v1/live/status")
async def api_live_status():
    """Report Gemini Live full-duplex voice readiness (never exposes keys)."""
    from core.env_setup import load_local_env
    from tools.live_session import live_voice_status

    load_local_env(ARANI_ROOT)
    return live_voice_status(getattr(gateway, "config", None))


@app.websocket("/api/v1/live/ws")
async def live_voice_websocket(websocket: WebSocket):
    """Full-duplex Gemini Live PCM audio bridge (16 kHz in -> 24 kHz out) with barge-in."""
    import base64
    import hmac
    import os
    from core.env_setup import load_local_env
    from tools.live_session import LIVE_IN_RATE, LiveSession, live_voice_status

    if websocket.headers.get("origin") and websocket.headers["origin"] not in LOCAL_UI_ORIGINS:
        await websocket.close(code=1008)
        return
    api_token = os.environ.get("ARANI_API_TOKEN", "").strip()
    if api_token:
        auth = websocket.headers.get("authorization", "")
        supplied = (auth[7:].strip() if auth.lower().startswith("bearer ") else "") or websocket.query_params.get("token", "")
        if not supplied or not hmac.compare_digest(supplied, api_token):
            await websocket.close(code=1008)
            return

    await websocket.accept()
    load_local_env(ARANI_ROOT)
    status = live_voice_status(getattr(gateway, "config", None))
    api_key = os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip()
    events_out: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    live = LiveSession(
        emit=events_out.put_nowait,
        allow_network=status["allow_network"],
        api_key=api_key,
        model=status["model"],
        voice=status["voice"],
    )

    async def _flush_emitted() -> None:
        while not events_out.empty():
            await websocket.send_json(events_out.get_nowait())

    preflight = live.start()
    await _flush_emitted()
    if not preflight.get("ok"):
        await websocket.close(code=1011)
        return

    try:
        from google import genai
        from google.genai import types
    except ImportError:
        await websocket.send_json({"type": "error", "message": "google-genai is not installed."})
        await websocket.close(code=1011)
        return

    live_config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=live.voice)
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        system_instruction=(
            "You are Arani, a concise, helpful local-first AI assistant in a live voice conversation. "
            "Keep spoken replies short, clear, and natural."
        ),
    )

    try:
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1alpha"})
        async with client.aio.live.connect(model=live.model, config=live_config) as session:
            live._set_state("listening")
            await _flush_emitted()

            async def _pump_upstream() -> None:
                while True:
                    msg = await websocket.receive_json()
                    mtype = str(msg.get("type") or "")
                    if mtype == "stop":
                        break
                    if mtype == "audio" and msg.get("data"):
                        pcm = base64.b64decode(msg["data"])
                        if len(pcm) > 256_000:
                            continue
                        await session.send_realtime_input(
                            audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={LIVE_IN_RATE}")
                        )
                    elif mtype == "text" and msg.get("text"):
                        await session.send_realtime_input(text=str(msg["text"])[:2000])
                    elif mtype == "end_turn":
                        await session.send_realtime_input(audio_stream_end=True)

            async def _pump_downstream() -> None:
                async for resp in session.receive():
                    upd = getattr(resp, "session_resumption_update", None)
                    if upd is not None and getattr(upd, "resumable", False) and getattr(upd, "new_handle", None):
                        live.handle_server_event(
                            {"sessionResumptionUpdate": {"resumable": True, "newHandle": upd.new_handle}}
                        )
                    sc = getattr(resp, "server_content", None)
                    if sc is None:
                        continue
                    in_tr = getattr(sc, "input_transcription", None)
                    if in_tr and getattr(in_tr, "text", None):
                        await websocket.send_json({"type": "transcript", "role": "user", "text": in_tr.text})
                    out_tr = getattr(sc, "output_transcription", None)
                    if out_tr and getattr(out_tr, "text", None):
                        await websocket.send_json({"type": "transcript", "role": "assistant", "text": out_tr.text})
                    mt = getattr(sc, "model_turn", None)
                    if mt and getattr(mt, "parts", None):
                        for part in mt.parts:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                live._set_state("speaking")
                                await _flush_emitted()
                                await websocket.send_json({
                                    "type": "audio",
                                    "data": base64.b64encode(inline.data).decode("ascii"),
                                    "rate": 24000,
                                })
                    ev_payload: dict[str, Any] = {}
                    if getattr(sc, "interrupted", False):
                        ev_payload["interrupted"] = True
                    if getattr(sc, "turn_complete", False):
                        ev_payload["turnComplete"] = True
                    if ev_payload:
                        live.handle_server_event({"serverContent": ev_payload})
                        await _flush_emitted()

            tasks = [asyncio.create_task(_pump_upstream()), asyncio.create_task(_pump_downstream())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            for d in done:
                exc = d.exception()
                if exc and not isinstance(exc, WebSocketDisconnect):
                    raise exc
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        msg = str(exc)
        if "402" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower():
            msg = "Gemini quota/credits exhausted. Check billing or key in Google AI Studio."
        try:
            await websocket.send_json({"type": "error", "message": msg[:280]})
        except Exception:
            pass
    finally:
        live.stop()
        try:
            await _flush_emitted()
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass


@app.get("/api/v1/personaplex/status")
async def api_personaplex_status():
    """Report NVIDIA PersonaPlex endpoint readiness (never exposes API keys)."""
    from core.env_setup import load_local_env
    from tools.personaplex import personaplex_status

    load_local_env(ARANI_ROOT)
    return personaplex_status(getattr(gateway, "config", None))


@app.websocket("/api/v1/personaplex/ws")
async def personaplex_websocket(websocket: WebSocket):
    """Bridge browser WebSocket clients to a configured NVIDIA PersonaPlex `moshi.server`."""
    import base64
    import hmac
    import ssl
    from core.env_setup import load_local_env
    from tools.personaplex import (
        MSG_AUDIO,
        MSG_HANDSHAKE,
        MSG_TEXT,
        build_personaplex_ws_url,
        decode_frame,
        encode_frame,
        personaplex_status,
    )

    if websocket.headers.get("origin") and websocket.headers["origin"] not in LOCAL_UI_ORIGINS:
        await websocket.close(code=1008)
        return
    api_token = os.environ.get("ARANI_API_TOKEN", "").strip()
    if api_token:
        auth = websocket.headers.get("authorization", "")
        supplied = (auth[7:].strip() if auth.lower().startswith("bearer ") else "") or websocket.query_params.get("token", "")
        if not supplied or not hmac.compare_digest(supplied, api_token):
            await websocket.close(code=1008)
            return

    await websocket.accept()
    load_local_env(ARANI_ROOT)
    status = personaplex_status(getattr(gateway, "config", None))
    if not status["allow_network"]:
        await websocket.send_json({
            "type": "error",
            "reason": "network",
            "message": "PersonaPlex requires security.allow_network: true.",
        })
        await websocket.close(code=1011)
        return
    if not status["configured"]:
        await websocket.send_json({
            "type": "error",
            "reason": "url",
            "message": "No PersonaPlex server configured. Set PERSONAPLEX_URL (e.g. http://host:8998).",
        })
        await websocket.close(code=1011)
        return

    voice_prompt = websocket.query_params.get("voice_prompt") or status["voice_prompt"]
    text_prompt = websocket.query_params.get("text_prompt") or status["text_prompt"]
    api_key = os.environ.get("PERSONAPLEX_API_KEY", "").strip() or None
    try:
        upstream_url = build_personaplex_ws_url(
            status["url"],
            voice_prompt=voice_prompt,
            text_prompt=text_prompt,
            api_key=api_key,
        )
    except ValueError as exc:
        await websocket.send_json({"type": "error", "reason": "url", "message": str(exc)})
        await websocket.close(code=1011)
        return

    try:
        import websockets
    except ImportError:
        await websocket.send_json({"type": "error", "message": "websockets package is not installed."})
        await websocket.close(code=1011)
        return

    ssl_ctx = None
    if upstream_url.startswith("wss://") and not status["verify_tls"]:
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

    await websocket.send_json({"type": "state", "state": "connecting"})
    try:
        async with websockets.connect(upstream_url, ssl=ssl_ctx, max_size=4 * 1024 * 1024) as upstream:
            async def _pump_up() -> None:
                while True:
                    msg = await websocket.receive_json()
                    mtype = str(msg.get("type") or "")
                    if mtype == "stop":
                        break
                    if mtype == "audio" and msg.get("data"):
                        payload = base64.b64decode(msg["data"])
                        if len(payload) <= 256_000:
                            await upstream.send(encode_frame(MSG_AUDIO, payload))

            async def _pump_down() -> None:
                async for raw in upstream:
                    if not isinstance(raw, (bytes, bytearray)):
                        continue
                    decoded = decode_frame(raw)
                    if decoded is None:
                        continue
                    kind, payload = decoded
                    if kind == MSG_HANDSHAKE:
                        await websocket.send_json({"type": "state", "state": "listening"})
                    elif kind == MSG_AUDIO and payload:
                        await websocket.send_json({
                            "type": "audio",
                            "codec": "opus",
                            "data": base64.b64encode(payload).decode("ascii"),
                            "rate": 24000,
                        })
                    elif kind == MSG_TEXT and payload:
                        text = payload.decode("utf-8", errors="replace")
                        if text:
                            await websocket.send_json({
                                "type": "transcript",
                                "role": "assistant",
                                "text": text,
                            })

            tasks = [asyncio.create_task(_pump_up()), asyncio.create_task(_pump_down())]
            done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            for d in done:
                exc = d.exception()
                if exc and not isinstance(exc, WebSocketDisconnect):
                    raise exc
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await websocket.send_json({"type": "error", "message": f"PersonaPlex error: {str(exc)[:220]}"})
        except Exception:
            pass
    finally:
        try:
            await websocket.send_json({"type": "state", "state": "closed"})
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass


@app.websocket("/api/v1/ws")
async def gateway_websocket(websocket: WebSocket):
    import hmac, os
    if websocket.headers.get("origin") and websocket.headers["origin"] not in LOCAL_UI_ORIGINS:
        await websocket.close(code=1008)
        return
    api_token = os.environ.get("ARANI_API_TOKEN", "").strip()
    if api_token:
        auth = websocket.headers.get("authorization", "")
        supplied = (auth[7:].strip() if auth.lower().startswith("bearer ") else "") or websocket.query_params.get("token", "")
        if not supplied or not hmac.compare_digest(supplied, api_token):
            await websocket.close(code=1008)
            return
    await websocket.accept()
    task_id = websocket.query_params.get("task_id")
    if task_id:
        task = await task_store.get(task_id)
        if task is None:
            await websocket.close(code=1008)
            return
        queue = await task_store.subscribe(task_id)
        cursor = 0
        try:
            while True:
                events = task.events[cursor:]
                if events:
                    cursor += len(events)
                    await websocket.send_json({"events": [e.model_dump(mode="json") for e in events],
                                               "next_cursor": cursor})
                if task.status in TaskStore.TERMINAL_STATUSES:
                    await websocket.close()
                    return
                await asyncio.wait_for(queue.get(), timeout=30)
        except (WebSocketDisconnect, TimeoutError):
            return
        finally:
            await task_store.unsubscribe(task_id, queue)
    ws_hub.register(websocket)
    loop = asyncio.get_running_loop()
    await ws_hub.broadcast("presence", {"event": "connected"})
    try:
        while True:
            raw = await websocket.receive_json()
            try:
                msg = WSRequestFrame.model_validate(raw)
            except Exception as exc:
                await websocket.send_json(WSResponseFrame(type="error", ok=False, payload={"detail": str(exc)}).model_dump())
                continue

            if msg.type == "ping":
                await websocket.send_json(WSResponseFrame(id=msg.id, type="pong", payload={"ok": True}).model_dump())
            elif msg.type in {"status", "health"}:
                snap = gateway.status_snapshot()
                await websocket.send_json(WSResponseFrame(id=msg.id, type=msg.type, payload=snap).model_dump())
            elif msg.type == "subscribe":
                subs = ws_hub.subscribe(websocket, msg.topics)
                await websocket.send_json(WSResponseFrame(id=msg.id, type="subscribed", payload={"topics": subs}).model_dump())
            elif msg.type == "unsubscribe":
                subs = ws_hub.unsubscribe(websocket, msg.topics)
                await websocket.send_json(WSResponseFrame(id=msg.id, type="unsubscribed", payload={"topics": subs}).model_dump())
            elif msg.type in {"chat", "task"}:
                idem_payload = {"type": msg.type, "prompt": msg.prompt, "channel": msg.channel, "user": msg.user}
                try:
                    cached = ws_idempotency.get(msg.idempotency_key, idem_payload)
                except ValueError as exc:
                    await websocket.send_json(WSResponseFrame(id=msg.id, type="error", ok=False, payload={"detail": str(exc)}).model_dump())
                    continue
                if cached is not None:
                    await websocket.send_json(WSResponseFrame(id=msg.id, type="chat_result", idempotency_replayed=True, payload=cached).model_dump())
                    continue

                # Drain this request's progress frames before sending its terminal frame.
                pending_events = []

                def _push_agent_event(ev: dict[str, Any]) -> None:
                    try:
                        pending_events.append(asyncio.run_coroutine_threadsafe(ws_hub.broadcast("agent", ev), loop))
                    except Exception:
                        pass

                if msg.type == "task":
                    res = await asyncio.to_thread(gateway.handle_request, msg.prompt, mode="agent", event_callback=_push_agent_event)
                else:
                    res = await asyncio.to_thread(gateway.handle_message, msg.prompt, msg.channel, msg.user, event_callback=_push_agent_event)
                if pending_events:
                    await asyncio.gather(*(asyncio.wrap_future(f) for f in pending_events), return_exceptions=True)
                ws_idempotency.put(msg.idempotency_key, idem_payload, res)
                await websocket.send_json(WSResponseFrame(id=msg.id, type="chat_result", payload=res).model_dump())
            elif msg.type == "node.invoke":
                if not gateway.verify_node_token(msg.node_id, msg.device_token):
                    await websocket.send_json(WSResponseFrame(id=msg.id, type="error", ok=False, payload={"detail": "Invalid device_token."}).model_dump())
                    continue
                idem_payload = {"type": "node.invoke", "node_id": msg.node_id, "command": msg.command, "params": msg.params}
                try:
                    cached = ws_idempotency.get(msg.idempotency_key, idem_payload)
                except ValueError as exc:
                    await websocket.send_json(WSResponseFrame(id=msg.id, type="error", ok=False, payload={"detail": str(exc)}).model_dump())
                    continue
                if cached is not None:
                    await websocket.send_json(WSResponseFrame(id=msg.id, type="node_result", idempotency_replayed=True, payload=cached).model_dump())
                    continue
                try:
                    res = gateway.invoke_node(msg.node_id, msg.command, approved=msg.approved, payload=msg.params)
                    ws_idempotency.put(msg.idempotency_key, idem_payload, res)
                    await websocket.send_json(WSResponseFrame(id=msg.id, type="node_result", payload=res).model_dump())
                except Exception as exc:
                    await websocket.send_json(WSResponseFrame(id=msg.id, type="error", ok=False, payload={"detail": str(exc)}).model_dump())
    except WebSocketDisconnect:
        pass
    finally:
        ws_hub.unregister(websocket)
        await ws_hub.broadcast("presence", {"event": "disconnected"})


_canvas_surfaces: dict[str, list[dict[str, Any]]] = {}


def _canvas_state_path() -> Path:
    return Path(getattr(gateway, "arani_root", Path("."))) / "data" / "canvas_state.json"


@app.get("/", response_class=HTMLResponse)
async def desktop_index():
    index = DESKTOP_DIST / "index.html"
    if index.is_file() and (DESKTOP_DIST / "assets").is_dir():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return HTMLResponse(
        "<h1>Arani desktop UI not built</h1><p>Run <code>npm run build</code> in <code>desktop/</code>.</p>",
        status_code=503,
    )


@app.get("/ui", response_class=HTMLResponse)
async def render_control_ui():
    return await desktop_index()


@app.get("/manifest.json")
async def pwa_manifest():
    return {
        "name": "Arani Obsidian Terminal",
        "short_name": "Arani",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#000000",
        "theme_color": "#0D0D0F",
    }


@app.get("/api/v1/canvas/state")
async def get_canvas_state(surface_id: str = "default"):
    if surface_id in _canvas_surfaces:
        return {"surface_id": surface_id, "components": _canvas_surfaces[surface_id]}
    p = _canvas_state_path()
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            comps = data.get(surface_id) or []
            if isinstance(comps, list):
                return {"surface_id": surface_id, "components": comps}
        except Exception:
            pass
    return {"surface_id": surface_id, "components": []}


@app.post("/api/v1/canvas/render")
async def render_canvas_update(body: dict[str, Any], raw_request: Request):
    _check_local_origin(raw_request)
    surface_id = str(body.get("surface_id") or "default").strip() or "default"
    components = body.get("components")
    if not isinstance(components, list):
        raise HTTPException(status_code=400, detail="components must be a list.")
    _canvas_surfaces[surface_id] = components
    p = _canvas_state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if p.is_file():
        try:
            existing = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
    existing[surface_id] = components
    p.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    await ws_hub.broadcast("canvas", {"surface_id": surface_id, "components": components})
    return {"status": "rendered", "surface_id": surface_id, "count": len(components)}


@app.get("/api/v1/canvas", response_class=HTMLResponse)
async def render_canvas_page():
    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Arani Canvas</title>
  <style>
    :root { color-scheme: dark; font-family: system-ui, -apple-system, sans-serif; }
    body { margin: 0; padding: 24px; background: #0f172a; color: #e2e8f0; }
    .card { max-width: 720px; margin: 0 auto; background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px; }
    h1 { margin: 0 0 8px; font-size: 1.25rem; }
    p { margin: 0 0 16px; color: #94a3b8; font-size: 0.95rem; }
    .nodes { display: grid; gap: 10px; }
    .node { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 12px; }
    .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; background: #334155; font-size: 0.75rem; margin-right: 6px; }
  </style>
</head>
<body>
  <main class="card">
    <h1>Arani Live Canvas</h1>
    <p>Local-first device node &amp; widget surface.</p>
    <section id="nodes" class="nodes">Loading registered nodes...</section>
  </main>
  <script>
    fetch('/api/v1/nodes')
      .then(r => r.json())
      .then(data => {
        const el = document.getElementById('nodes');
        const nodes = data.nodes || [];
        if (!nodes.length) {
          el.textContent = 'No device nodes registered.';
          return;
        }
        el.innerHTML = '';
        for (const n of nodes) {
          const div = document.createElement('div');
          div.className = 'node';
          const title = document.createElement('strong');
          title.textContent = `${n.node_id} (${n.platform}) `;
          div.appendChild(title);
          for (const cap of (n.capabilities || [])) {
            const span = document.createElement('span');
            span.className = 'badge';
            span.textContent = cap;
            div.appendChild(span);
          }
          el.appendChild(div);
        }
      })
      .catch(() => { document.getElementById('nodes').textContent = 'Failed to load nodes.'; });
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


_PREVIEW_SUFFIXES = {
    ".html", ".htm", ".svg", ".md", ".txt", ".csv", ".json",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".css", ".log",
}
_PREVIEW_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", ".pytest_cache"}


def _preview_workspace_root() -> Path:
    cfg = getattr(gateway, "config", None) or {}
    configured = (cfg.get("workspace") or {}).get("root")
    if configured:
        return Path(configured).resolve()
    return (Path(gateway.arani_root) / "workspace" / "projects").resolve()


def _resolve_preview_file(rel_path: str) -> Path:
    root = _preview_workspace_root()
    raw = str(rel_path or "").replace("\\", "/").lstrip("/")
    if not raw or "\0" in raw:
        raise HTTPException(status_code=400, detail="Invalid preview path.")
    parts = Path(raw).parts
    if any(p in {"..", "."} or p.startswith(".") for p in parts):
        raise HTTPException(status_code=400, detail="Hidden or traversal paths are not allowed.")
    target = (root / raw).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=403, detail="Path escapes workspace root.") from None
    if not target.is_file() or target.suffix.lower() not in _PREVIEW_SUFFIXES:
        raise HTTPException(status_code=404, detail="Previewable file not found.")
    return target


@app.get("/api/v1/workspace/files")
async def list_workspace_preview_files(limit: int = 30):
    from datetime import datetime, timezone

    root = _preview_workspace_root()
    if not root.is_dir():
        return {"files": []}
    rows: list[dict[str, Any]] = []
    for item in root.rglob("*"):
        if not item.is_file() or item.suffix.lower() not in _PREVIEW_SUFFIXES:
            continue
        rel = item.relative_to(root)
        if any(p in _PREVIEW_SKIP_DIRS or p.startswith(".") for p in rel.parts):
            continue
        try:
            st = item.stat()
        except OSError:
            continue
        rel_str = str(rel).replace("\\", "/")
        rows.append({
            "path": rel_str,
            "name": item.name,
            "ext": item.suffix.lower(),
            "size": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
            "preview_url": f"/api/v1/workspace/preview/{rel_str}",
        })
    rows.sort(key=lambda r: r["modified_at"], reverse=True)
    return {"files": rows[: max(1, min(int(limit or 30), 100))]}


@app.get("/api/v1/workspace/preview/{rel_path:path}")
async def preview_workspace_file(rel_path: str):
    from fastapi.responses import Response

    target = _resolve_preview_file(rel_path)
    ext = target.suffix.lower()
    content = target.read_text(encoding="utf-8", errors="replace")
    headers = {"X-Content-Type-Options": "nosniff"}
    if ext in {".html", ".htm"}:
        headers["Content-Security-Policy"] = "sandbox allow-scripts allow-forms;"
        media_type = "text/html; charset=utf-8"
    elif ext == ".svg":
        headers["Content-Security-Policy"] = "sandbox;"
        media_type = "image/svg+xml; charset=utf-8"
    else:
        media_type = "text/plain; charset=utf-8"
    return Response(content=content, media_type=media_type, headers=headers)


@app.post("/api/v1/workspace/open")
async def open_workspace_preview(body: dict[str, Any], raw_request: Request):
    import webbrowser
    from urllib.parse import urlparse

    _check_local_origin(raw_request)
    target = str(body.get("target") or "").strip()
    if not target:
        raise HTTPException(status_code=400, detail="target is required.")
    parsed = urlparse(target)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        url = target
    elif parsed.scheme:
        raise HTTPException(status_code=400, detail="Only http(s) URLs or workspace-relative paths are allowed.")
    else:
        resolved = _resolve_preview_file(target)
        rel = str(resolved.relative_to(_preview_workspace_root())).replace("\\", "/")
        base = str(raw_request.base_url).rstrip("/")
        url = f"{base}/api/v1/workspace/preview/{rel}"
    opened = False
    if body.get("open_browser", True):
        try:
            opened = bool(webbrowser.open(url, new=2))
        except Exception:
            opened = False
    return {"ok": True, "url": url, "opened": opened}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765)
