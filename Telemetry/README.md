# Arani Telemetry

Structured local-only activity and failure tracking (no external upload, zero extra dependencies).

## Files written at runtime
- `events-YYYY-MM-DD.jsonl` — daily append-only stream of component events (`ok`, `failed`, `paused`, `escalated`, `needs_review`).
- `failures.jsonl` — dedicated append-only ledger of every failure/error for fast root-cause debugging.

## Quick inspection
```powershell
uv run --no-sync python -m Telemetry.tracker
```
Or via API: `GET /api/v1/telemetry/summary?days=7`

## Hooked boundaries
- `tools/registry.py` (`ToolRegistry.execute` — all tools, timing + failures)
- `core/pi_runtime.py` (blocked/failed runtime tool calls)
- `core/llm.py` (`_create_completion_with_autoload` errors)
- `core/gateway.py` (every request intent, status, latency)
- `core/heartbeat.py` (daily brief / wake-up ticks)
- `core/connector_sync.py` (all connector sync outcomes)
- `api/app.py` (HTTP 5xx & unhandled exceptions)

Sensitive keys (`token`, `password`, `api_key`, `secret`, `authorization`) are redacted automatically before writing.
