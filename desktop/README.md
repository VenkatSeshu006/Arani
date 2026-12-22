# Arani Desktop

The new Arani desktop interface follows the architecture's conversation-first layout: workspace navigation on the left, the active view and persistent task composer in the center, and live runtime/context on the right. It uses React and TypeScript, with the Obsidian, Terminal Green, Cyan, Amber, Violet, Magenta, and Electric Blue palette.

## Run the interface

```powershell
Set-Location desktop
npm install
npm run dev
```

Open the loopback URL printed by Vite (default `http://127.0.0.1:5173`). To build and type-check:

```powershell
npm run build
```

The frontend checks `GET /api/v1/health` and submits prompts only to `POST /api/v1/chat` after the health endpoint responds successfully. In development, `/api/v1` is proxied to `http://127.0.0.1:8765`. Set `VITE_ARANI_API_BASE` to change the API base. When the API is unavailable, the UI shows explicit offline and empty states, disables submission, and does not invent tasks, model status, metrics, or activity. The frontend is a presentation layer; it never owns task execution.

The root `Start-Arani-UI.ps1` script starts `api.app:app` for this API and serves the built `desktop/dist` bundle on `/` and `/ui`. Task history and ordered events are persisted by the backend; the frontend uses a task subscription on `/api/v1/ws?task_id=...` and falls back to `/api/v1/tasks/{id}/events?after=...` for cursor-based progress, includes the `FloatingSkydive` voice/chat overlay backed by `/api/v1/speech/*` and `/api/v1/desktop/*`, and provides a CRM workspace (`/api/v1/crm/*`). The desktop controller itself is bounded and may return `needs_review` when screen evidence does not meet the task's explicit completion criterion; see [../docs/OPERATIONS.md](../docs/OPERATIONS.md) for its safety limits.
