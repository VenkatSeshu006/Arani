# Arani Local API

The FastAPI gateway in `api/app.py` exposes Arani task, approval, model, and local integration endpoints. `run_api.py` starts it at `http://127.0.0.1:8765`; it is intended for local use only.

## Run

```powershell
uv sync --locked
uv run run_api.py
```

The gateway initializes Foundry Local when available. Model-backed work requires the configured local endpoint and model. The API binds to loopback; do not expose it on a LAN or public interface.

## Main endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/health` | Gateway/model routing status |
| `POST` | `/api/v1/chat` | Queue a prompt or task |
| `GET` | `/api/v1/tasks` | List tasks with bounded pagination |
| `GET` | `/api/v1/tasks/{task_id}` | Get task, result, and history |
| `POST` | `/api/v1/tasks/{task_id}/cancel` | Request cooperative cancellation |
| `GET` | `/api/v1/events/{task_id}` | Stream task events using SSE |
| `GET` | `/api/v1/approvals` | List pending approvals |
| `POST` | `/api/v1/approvals/{approval_id}/resolve` | Resolve a pending approval |
| `GET` / `POST` | `/api/v1/speech/*` | Native local TTS/STT status, synthesis, and transcription |
| `POST` | `/api/v1/desktop/*` | Screen capture and `skydive_annotate_target` crosshair annotation |
| `GET` / `POST` | `/api/v1/crm/*` | Local CRM contacts, deals, activities, pipeline, and search |
| `GET` / `POST` | `/api/v1/canvas/*` | Generative Canvas surface state and rendering |

Additional local endpoints expose models, gateway status, saved response constraints, Codex files, triggers, plugins, and device nodes. Their current schemas and authorization boundaries are defined in `api/app.py`; API availability does not imply each integration is enabled or production-qualified.

## Task example

```powershell
$task = Invoke-RestMethod `
  -Method Post `
  -Uri http://127.0.0.1:8765/api/v1/chat `
  -ContentType 'application/json' `
  -Body (@{ prompt = 'What is 2 + 2?' } | ConvertTo-Json)

Invoke-RestMethod "http://127.0.0.1:8765/api/v1/tasks/$($task.task_id)"
```

Tasks and ordered event history use the UI session persistence boundary at `data/arani_ui_sessions.db`. Interrupted work is not automatically replayed as a new task. Check the returned status and evidence before treating an outcome as complete.

## Local browser boundary

Mutating routes accept browser `Origin` headers only from the explicit local UI origins configured by the API. Requests without an `Origin` header remain available for local scripts and clients. CORS/origin checks are CSRF mitigations, **not authentication**: another local process running as the same Windows user can call the loopback API. Do not bind the API to a network interface or treat it as a multi-user service.

The desktop preview started by `Start-Arani-UI.ps1` uses `ui.server:app`, which provides its own desktop task/event routes. The FastAPI gateway started by `run_api.py` uses an SSE event route; do not assume the desktop preview's cursor-based event contract is served by this process.

## Validate changes

```powershell
uv sync --locked
uv run python -m pytest tests\test_api.py -q
```

See [Operations](../docs/OPERATIONS.md) for runtime limits and [Deployment](../docs/DEPLOYMENT.md) for local release gates.
