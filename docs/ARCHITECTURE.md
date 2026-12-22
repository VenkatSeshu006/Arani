# Arani Architecture (Current Checkout)

Arani is a local-first Python application with a React/TypeScript desktop interface. The components below describe current code paths, not a promise that every capability is production-qualified.

## Request and execution paths

```text
CLI (arani.py)
  -> AraniGatewayHub (core/gateway.py)
     -> LangGraph intent workflow
        -> chat/clarify response
        -> PiAgentRuntime when agent.runtime is pi and no orchestrator factory is supplied
           -> bounded VerifiedTask paths or a model-driven tool loop
        -> otherwise AraniAgent for eligible L3 tasks or OrchestratorAgent

Desktop (desktop/dist or Vite proxy)
  -> api.app HTTP and WebSocket endpoints on loopback port 8765
     -> TaskStore with UISessionStore persistence
     -> AraniGatewayHub -> PiAgentRuntime with approval broker

FastAPI gateway (run_api.py -> api.app)
  -> AraniGatewayHub with an approval-aware orchestrator when Pi is disabled
  -> TaskStore backed by UISessionStore
```

The standard CLI and desktop use the configured gateway runtime. CLI tasks with an MCP manager can use the specialized terminal handler. The legacy Starlette application in `ui/server.py` remains available for compatibility tests and has its own execution path. Neither launcher targets it. Keep the gateway and legacy service off the same port.

## Models and configuration

- `config.yaml` provides local model IDs, the Foundry Local loopback endpoint, workspace root, safety settings, and memory/MCP defaults.
- `core/model_router.py` selects configured local models by request/role. Optional deterministic complexity routing is controlled by `model.routing.adaptive_enabled`; it is disabled by default and has not been qualified with live workload benchmarks.
- `core/llm.py` validates local endpoints. Optional provider configuration is controlled by the checked `config.yaml`; see the network/MCP caveat below rather than assuming all external paths are disabled.
- `security.allow_network` gates Arani-managed web/research features; it is not an operating-system network sandbox. In the current `config.yaml`, `allow_network` and `web_research_enabled` are `true`; Zapier and Cloudflare MCP entries are also marked enabled. Reconcile these runtime values with the operational/security policy before enabling Arani for restricted network use. The existing Windows egress policy has not passed runtime acceptance.

## Tools and approval

- The desktop tool catalogs use the configured registry. Agent and lane allowlists further narrow execution. Vision registers its own desktop and OCR tools. A catalog entry alone does not establish that a specific agent can execute it.
- Pi uses `agent.max_steps` for its model loop unless the caller supplies an explicit limit. Verified tasks and skill-guided workflows (`skills/library/`, 67 structured skills) use bounded operations.
- Windows desktop control works independently of any browser via `tools/advanced_desktop_tools.py` (`ApplicationLauncher` with friendly app aliases and URI schemes, `WindowManager`), `tools/desktop_tools.py` (`skydive_annotate_target`), and direct `core/frontdoor.py` routing (`_handle_windows_desktop_command`), bounded by `skydive-desktop-steer` approval tiers.
- Speech I/O (`tools/speech.py`, `/api/v1/speech/*`, `speech_speak` / `speech_listen`) uses native Windows `System.Speech` (plus optional `faster_whisper`) on the backend rather than browser `SpeechRecognition`.
- Integration onboarding (`core/env_setup.py`, `/connect <service>`, `integration_guide`) supports built-in presets (`imap`, `smtp`, `notion`, `github`, `linear`, `gcal`, `zapier`, etc.) and live web lookup fallback for arbitrary services; outbound mail uses stdlib `smtplib` (`send_smtp_email` / `email_send`) with fail-closed `allow_network` checks.

- `core/agent.py` constructs registered tools and applies task/role-specific tool allowlists.
- Workspace tools resolve paths within the configured workspace; operations that can write or trigger high-impact effects have explicit checks and/or approval callbacks.
- `agents/orchestrator_agent.py` maintains the supervised task workflow, checkpoints, review/repair limits, delegation, and evaluation. Its deterministic `TaskCritic` checks plan structure and matching step execution/verification records before accepting a completed report; this is not a semantic correctness oracle.
- `core/planner.py` validates planner actions, contiguous numbering, backward-only dependencies, and a bounded plan size; malformed generated plans receive one repair attempt. Runtime re-planning from observed step outcomes remains limited to existing supervisor repair behavior.
- Desktop control is intentionally bounded; see [Operations](OPERATIONS.md) for action limits and acceptance gaps.
- Plugin, MCP, and skill loaders have different activation behavior. Repository onboarding is inspect-first and revision-pinned; CLI/plugin activation and MCP activation remain distinct. Inspection does not imply code safety; review the operational guidance before enabling integrations.
- `tools/document_design.py` provides read-only PPTX geometry/density checks and content-density heuristics. It does not automatically apply theme tokens or redesign/publish a replacement. `tools/foundry_soak.py` provides a bounded local-only test runner, but a runner existing is not evidence that a live soak passed.

## Persistence and local data

- `ui/session_store.py` stores task/session snapshots, ordered events, checkpoints, artifacts, approvals, idempotency records, and related UI state in SQLite. Its task save path validates the session ID and status directly; event writes and replay use the shared `TaskEvent` contract and per-session sequence.
- `api/task_store.py` constructs the shared `TaskContract` for API task writes before using the UI session store. The API and UI task paths therefore share persistence but not an identical task-validation boundary; validate both interfaces separately.
- `memory/` stores local memory and profile data; other persistent state is under `data/` and `memory/`.
- SQLite uses WAL. Arani does not provide application-level database encryption; disk encryption and backup/restore remain operator responsibilities.
- Shutdown/restart does not mean arbitrary interrupted side effects are safe to replay. Inspect task status and evidence before retrying.

## Local interfaces and security boundary

- `run_api.py` binds the FastAPI gateway to `127.0.0.1:8765`.
- `Start-Arani-UI.ps1` starts `api.app` on loopback (`127.0.0.1:8765`), serving the unified React + TypeScript UI (`desktop/dist`, Muse Dash light theme + Obsidian Terminal dark theme, `FloatingSkydive`, `CRMWorkspace`, and `PluginManager`) at `/` and `/ui`.
- CORS and exact local-origin checks mitigate browser cross-site requests; they are not authentication. These services are for one local user and must not be exposed to a LAN or public network.
- Arani-managed network features are disabled unless configured. This does not prevent arbitrary installed dependencies or child processes from using the host network; host-level egress remains unaccepted.

For deployment staging and release gates, see [Deployment](DEPLOYMENT.md). For task-operation limits, see [Operations](OPERATIONS.md).

## Verified Work Mode (Optional, Default OFF)

Enable `verified_work.enabled: true` in `config.yaml` to gate deliverable categories (`report`, `memo`, `document_review`) through `core/verification/` (`record_fact`, `submit_result`, `request_input`), SQLite WAL checkpoints (`arani resume <task_id>`), confidential-doc quarantine, and human `deliverable_signoff` before any file is written.
This is a **structural and evidence check** (verbatim source quote verification and deterministic rules), not proof of semantic correctness. Release status remains **supervised-local only**.
