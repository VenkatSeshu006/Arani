# Arani Operations (Local Windows)

This guide reflects the current Arani checkout. A clean-machine installation and full host-security acceptance have not yet been completed; see [PHASE_STATUS.md](PHASE_STATUS.md) before treating Arani as ready for unattended or hostile-input use. See the [local deployment plan](DEPLOYMENT.md) for staging, upgrade, rollback, and release gates.

The API and desktop backend are local single-user services. Loopback binding and browser-origin checks are not authentication; do not expose them to a LAN or public network.

## Start Arani

Arani is designed to use Foundry Local on this machine. [config.yaml](../config.yaml) points to `http://127.0.0.1:64733/v1`, with `qwen2.5-coder-3b-instruct-generic-gpu:2` for chat and `qwen3-embedding-0.6b-generic-cpu:1` for knowledge search. A prior local smoke check verified the daemon, live model-backed inference, and semantic knowledge search through Arani. If Foundry is stopped, start it and load the configured models:

```powershell
foundry server start --port 64733 --idle-timeout 30
foundry model load qwen2.5-coder-3b-instruct-generic-gpu:2
foundry model load qwen3-embedding-0.6b-generic-cpu:1
```

`AraniLLM` checks `foundry server status --output json`, accepts only a local HTTP endpoint, and falls back to the configured loopback endpoint. Discovered ports can change after a restart; ensure the active endpoint matches the configuration. The local server must be ready and expose the configured model before Arani can answer model-backed requests.

From the repository root, sync dependencies and run Arani through UV:

```powershell
uv sync --locked
uv run arani.py
```

`uv run` uses the project `.venv` created and managed by UV. Do not invoke the venv Python directly; use `uv run` for project commands.

Type `exit` to stop. Arani starts the background scheduler before opening the CLI. Due persisted jobs may run as soon as the process starts, including the workspace actions authorized when those jobs were created; they do not request a new interactive approval on every run. Review or pause schedules before startup if unattended execution is not wanted. If MCP is enabled and server entries are configured, Arani also starts those server processes at startup. **Configuration caveat:** the current `config.yaml` does not have an empty server list: it marks Zapier and Cloudflare MCP entries enabled and sets `allow_network: true` plus `web_research_enabled: true`. Environment credentials are referenced by name. Inspect and reconcile this config with your intended policy before startup; these settings do not provide OS-level network isolation.

## Browser and service access

- Ask for a browser by name. Media tasks use its regular profile without inspecting account identity. If a service asks you to sign in, finish in that browser before retrying. Opening the page alone does not verify playback.
- Type `/connect gmail` or ask Arani to connect Gmail. A Google Desktop OAuth client registration must be available at `~/.arani/google-client.json` or through `GOOGLE_OAUTH_CLIENT_ID` and the associated client secret. Without registration the terminal opens Gmail for manual use only.
- Gmail consent requests read-only access. The email reader uses an explicitly configured IMAP host first. Otherwise it can fetch Gmail headers and previews with network access enabled. Sending requires separate configuration. Tokens are stored in plaintext in the local `.env` file. Keep credentials out of shared archives and logs.
- Use `/cloud on` only when prompts may leave the machine. Use `/cloud off` to disable cloud inference for the session. Web and MCP traffic have separate controls.
- The Cloudflare MCP entry references `ARANI_CLOUDFLARE_API_TOKEN` and allows only `docs`, `search` and `whoami`. Check actual server availability before relying on these names. Local plugin validation does not establish authenticated access.

## Local inference limits

With the configured loopback Foundry Local endpoint and locally installed model, inference does not consume a hosted-provider API quota. This does not mean execution is unlimited: Arani applies a bounded step budget (`agent.max_steps`, currently 15 for general tasks), per-call token limits, tool timeouts, and repetition guards. Recognized code-change workflows receive a bounded recovery budget based on required stages. Local speed and capacity still depend on available CPU/GPU/NPU memory, model size, and other processes. If the endpoint is changed to a hosted provider, that provider's quotas and billing apply.

The failed calculator session was not rejected by a rate limiter. Its recorded tool errors were three `FileNotFoundError` results for `calculator/calculator.py`; Arani then exhausted its configured 15-step budget. The project-relative read-path and source-context workflow handling have since been fixed and covered by regression tests.

The project dependency source is `pyproject.toml` with the committed `uv.lock`; `.python-version` selects Python 3.13. A clean install has not yet been acceptance-tested. From the repository root, use:

```powershell
uv sync --locked
uv run python -m pytest -q
```

`pyproject.toml` and `uv.lock` are the sole supported project dependency source.

Playwright browser installation is needed only for browser-rendering workflows; browser routing is not an OS network sandbox. The existing per-executable firewall scripts are legacy defense-in-depth and do not enforce the required process-tree boundary. The egress probe now requires four known-reachable endpoints (public/private IPv4/IPv6), separate baseline and Arani Python executables, and running Foundry/UI loopback services. Use real endpoints and ports that the baseline can reach; documentation-only and unreachable addresses are not valid probes:

```powershell
.\security\TEST_ARANI_NETWORK_ISOLATION.ps1 `
  -BaselinePython 'C:\path\to\system\python.exe' `
  -ProtectedPython '.\.venv\Scripts\python.exe' `
  -PublicIPv4Endpoint 'tcp://<known-public-ipv4>:<port>' `
  -PrivateIPv4Endpoint 'tcp://<known-private-ipv4>:<port>' `
  -PublicIPv6Endpoint 'tcp://[<known-public-ipv6>]:<port>' `
  -PrivateIPv6Endpoint 'tcp://[<known-ula-ipv6>]:<port>'
```

The script compares baseline reachability, checks the Arani Python process and one PowerShell child, and requires successful Foundry/UI loopback responses. It exits with status `2` even when those configured probes pass: that result is diagnostic only and does not prove arbitrary child-process containment. Do not claim offline isolation or unattended safety until the OS-level process-tree boundary is independently demonstrated.

## Current safety settings

- Workspace file tools are rooted at `C:/AI-Lab/Arani/workspace/projects` by default.
- Arani includes bounded, read-only `extract_image_text` using Windows OCR and `transcribe_wav` using the installed local `System.Speech` recognizer, plus explicit-request `synthesize_speech` that creates a new workspace WAV without overwriting existing files. `capture_microphone_speech` is exposed only for an explicit listen/record/capture/transcribe request, runs for at most 20 seconds, returns an untrusted transcript, and does not save audio. Processing stays local. Synthesis requires the exact requested output path. Synthetic media passed through Arani; physical microphone behavior, representative user media, language/runtime variation, and isolated no-network acceptance remain open.
- Structured document requests can use the read-only DataAgent for CSV, JSON, and XLSX summaries and bounded text extraction from DOCX body paragraphs, PDFs, and PPTX slide text. CSV analysis is limited by the text-file size cap, 10,000 scanned rows, 200 columns, and bounded samples; JSON summaries cap inspected array items and object fields; XLSX summaries cap the package, sheets, rows, columns, and sample size; formulas are not recalculated and Excel date/number formats are not interpreted. DOCX extraction caps the package, archive entries, XML, and extracted text. PDF extraction uses pypdf in strict mode, caps files at 10 MB, cross-reference entries at 100,000, pages at 100, and text at 100,000 characters; encrypted files fail closed, and scanned-image OCR, attachments, and annotations are omitted. PPTX extraction caps the package at 10 MB, entries at 1,000, slides at 50, each slide XML part at 5 MB, and text at 100,000 characters; speaker notes, images/OCR, charts, and embedded files are omitted. These tools do not modify files and mark extracted content as untrusted.
- Desktop automation is bounded to five observe/act iterations per request and supports click, type, navigation-key, app-launching (`ApplicationLauncher` with Windows app aliases and `ms-settings:` URIs), window management (`WindowManager`: list, focus, minimize, maximize), and crosshair target annotation (`skydive_annotate_target`). Clicks are limited to the captured display; OCR-grounded targets must be unique and sufficiently confident. Text entry is capped at 500 characters, must be grounded in text explicitly supplied by the user, and refuses credential-like content. Destructive, external-side-effect, installation, and credential/security changes require supervisor approval. A task is reported completed only when OCR confirms the user's explicit expected screen text; otherwise it returns `needs_review`. This is not a general-purpose desktop controller or an OS security boundary. The session lease serializes control within one Arani process only.
- Outbound email via SMTP (`email_send` tool and `EmailChannelAdapter`) uses Python `smtplib` over `STARTTLS` (port 587) or `SMTP_SSL` (port 465) with `ARANI_SMTP_HOST`, `ARANI_SMTP_USER`, `ARANI_SMTP_PASSWORD`, and optional `ARANI_SMTP_PORT` / `ARANI_SMTP_FROM`. It fails closed when `security.allow_network` is `false` and rejects CR/LF header injection.
- Service onboarding (`/connect <service>`, `core/env_setup.py`, `integration_guide`) covers built-in presets (`imap`, `smtp`, `notion`, `github`, `linear`, `gcal`, `zapier`, etc.) and uses live web lookup when enabled to guide setup for other services.
- Arithmetic requests can use the local read-only `calculate` tool. It accepts only bounded numeric expressions and basic arithmetic; it does not execute Python expressions or function calls.
- Public web tools are available only when both `security.allow_network` and `security.web_research_enabled` are `true`. The current checked-in `config.yaml` sets both to `true`; web/research tools may therefore be registered. This application setting is not an operating-system egress control.
- Repository-backed capabilities use `manage_capabilities`: inspect a plugin, skill, or MCP repository before installation. Remote inspection/install requires `security.allow_network: true`; remote installation must use the exact full Git revision returned by inspection and explicit user approval. Inspection reads manifests and skill instructions without importing or executing source. It is not a security audit of arbitrary plugin code. Automatic configuration proposal generation remains incomplete; review command, arguments, environment names, allowlists, and setup effects manually.
- Plugin installation enables the plugin for subsequent Arani startup; review its source before approving because plugin entrypoints can execute when loaded. Skill installation stores only the parsed `SKILL.md` content in the local library and does not execute repository code. MCP installation stages the repository and config entry but keeps that server disabled; dependencies are not installed. Review its command, arguments, environment, working directory, tool allowlist, and trusted read-only allowlist before explicitly enabling it. Untrusted tool executions require explicit approval in the CLI.
- Workflow lessons use a fixed list of generic quality categories, not task text or conversation history. Evaluator-derived candidates need outcomes from at least two tasks plus explicit promotion approval and a passing focused regression suite; user corrections are only candidates when explicitly described as general workflow lessons.
- Persistent memory is local in `memory/arani_memory.db` and is enabled by default; task/action recording also default to enabled. Users can review bounded session history and explicitly delete a completed session or completed history older than a chosen age; running sessions are protected and automatic retention is off. Saved facts have explicit deletion, and the request-scoped hygiene report only returns bounded candidates without deleting. Arani uses SQLite WAL without application-level encryption; host disk-encryption status is unchecked, and logical deletion does not guarantee secure erasure from WAL/SSD remnants. Set `memory.enabled: false` before startup to disable memory for a run.
- Arani source edits are available only after an explicit request to change Arani itself. The interactive CLI shows the proposed diff, candidate test target/hash, and approval defaults to deny. The background scheduler constructs AraniAgent without an upgrade-approval callback, so scheduled jobs fail closed if they attempt Arani source changes. Source writes are limited to Python under `agents/`, `core/`, `integrations/`, `tests/`, `tools/`, and top-level `arani.py`; config, security scripts, data, and backups are outside this tool's target list.
- Arani source changes require `validate_arani_source_candidate` to pass the selected bounded pytest target inside `tests/` against a temporary copy before the approval prompt. The checkout is not changed during candidate validation. Pytest is limited to 30 seconds, but it runs project test code with the current Windows user's permissions; it is not an OS sandbox and does not enforce network denial.

## Development improvement checks

The current checkout includes a deterministic plan/execution critic, structural plan validation with one bounded repair attempt, opt-in adaptive model routing (disabled by default), a local-only bounded Foundry soak runner, Harness outcome/paired-score helpers, and read-only PPTX layout/content-density diagnostics. These are implementation foundations, not release qualification. No live soak or causal Harness improvement is established. The PPTX audit does not automatically redesign slides. Run `tests/test_requested_improvements.py` and `tests/test_document_design.py` for their focused checks.

## Run tests

From the repository root:

```powershell
uv sync --locked
uv run python -m pytest -q
```

See [PHASE_STATUS.md](PHASE_STATUS.md) for verified suite counts, focused desktop-automation coverage, and remaining acceptance work. The runner's `execution.pytest_enabled`, `execution.python_enabled`, and `execution.timeout_seconds` settings apply to both workspace and Arani-source test tools.

## Open the UI

For a single server, build the desktop with `npm.cmd --prefix desktop ci` and `npm.cmd --prefix desktop run build`. Then run `uv run run_api.py` and open http://127.0.0.1:8765/. The older control page is at /ui. Optional ARANI_PORT selects another loopback port for the built client. The development proxy targets 8765.

The architecture-aligned React + TypeScript frontend is in [desktop/](../desktop/). Install dependencies and start the loopback preview from the repository root:

```powershell
Push-Location desktop
npm install
Pop-Location
.\Start-Arani-UI.ps1
```

The script starts the React preview at `http://127.0.0.1:5173` and `api.app:app` on loopback port `8765`; stop both with `.\Stop-Arani-UI.ps1`. The frontend submits and lists tasks through `/api/v1`, displays progress separately from the assistant's final response, and uses task WebSockets with cursor-based HTTP fallback. Task and event history is stored in `data/arani_ui_sessions.db`. Protected actions use the backend approval routes. See [desktop/README.md](../desktop/README.md) for details.

For a single terminal command, install the per-user command from the repository root:

```powershell
.\Install-Arani-Command.ps1
arani ui
arani stop
arani chat
```

`arani start` is an alias for `arani ui`; add `-NoBrowser` to start without opening a browser. Run `arani chat` for the interactive assistant and type `exit` to quit. The installer adds `%LOCALAPPDATA%\Arani\bin` to the current user's `PATH`, makes the command available in the current PowerShell session, and persists the setting for future terminals. Rerun the installer after moving the repository; remove the command and its PATH entry with `.\Install-Arani-Command.ps1 -Uninstall`.

## Recovery and known limits

- Desktop automation has focused safety, API, UI-server, acceptance, and orchestration coverage, but has not yet been accepted end-to-end against representative applications and display configurations. OCR verification is limited to explicit expected screen text, so tasks without a clear observable criterion correctly remain `needs_review`. The action set does not include arbitrary shell commands, unrestricted key input, or unattended interaction with every application.
- If Foundry Local is stopped or the configured model is unavailable, model-backed requests fail; CLI startup alone does not prove inference is available. Start or repair the local Foundry service with the installed Foundry tooling, then confirm it reports ready and exposes the configured model before retrying.
- Scheduled jobs persist in `data/arani_scheduler.db`. On process startup, jobs left in `running` after a crash are marked failed. Ask Arani to list scheduled jobs, review the failed job and its last error, then explicitly ask it to retry that job. Retry is limited to a known failed job and schedules it for immediate execution; review the task and failure before retrying.
- Existing probes established that protected Arani Python and Chromium could reach a private test gateway; egress is not accepted. Foundry Local loopback has been reachable in prior probes. The replacement probe is diagnostic only and has not been run with four known-reachable endpoints. `security.allow_network: false` disables Arani-managed web/research features but is not an OS-level sandbox. Exact replies and one live calculation passed prior checks; broader live task quality remains open.
- Webpage retrieval pins HTTP/HTTPS connections to the validated public IP. Playwright browser traffic remains subject to its separate DNS and network-isolation limitations. External page content is untrusted; prompt-injection controls are not a guarantee.
- Citation and exact-quote checks are screening evidence, not proof that a source entails a claim or that a claim is true. Reports that are not marked `supported` require human review.

## Release acceptance still open

1. Select and prove an OS-enforced process-tree boundary for all non-loopback traffic, including public/private IPv4/IPv6, while preserving required loopback and leaving unrelated Windows applications unaffected.
2. Package an app-owned UI runtime and signed per-user installer; validate clean install, upgrade, rollback, uninstall, and user-data preservation.
3. Run a clean-machine setup and the documented local-model, workspace, browser, scheduler, memory, source-approval, MCP, generated-artifact, and desktop acceptance checks.

## Verified Work Operations

- Config flags (`config.yaml`): `verified_work.enabled` (`false`), `categories`, `max_refusals` (`3`), `case_dir_root` (`workspace/projects/cases`), `confidential_docs` (`[]`), `require_signoff` (`true`).
- CLI resume: `arani resume <task_id> [--reply "..."]`.
- Interrupted writes are never replayed automatically; they transition to `needs_review`.
- Benchmark evidence: `results/verified-work-20261219/report.json` (`python benchmarks/verified_work_benchmark.py`).

## Schedule expiry and cancellation

When creating a job through manage_scheduled_task, supply approval_expires_at as an ISO timestamp with timezone after the first run to limit future starts. Omitting the field preserves existing schedules without an expiry. Expired jobs fail before the executor runs. Cancel and recreate with fresh authorization. Cancellation cannot undo an external effect already in progress. Inspect interrupted runs before retrying.

## Cloudflare checks and Windows desktop qualification

The registry exposes `search_cloudflare_documentation(query)` when both security network and web research flags are true. It sends the requested search to the public Cloudflare documentation MCP endpoint on demand without an account token. Treat returned content as external data. Account-specific access uses the separate Cloudflare MCP entry. Configure it through `/connect cloudflare` and restart Arani. Confirm discovery of permitted tools and a successful read before claiming account access.

Run `python -m tests.acceptance.prepare_windows_guest` to stage the disconnected Windows Sandbox fixture. Launch the printed Arani.wsb on a Sandbox-enabled host. Record the guest DPI and all five verified outcomes. Repeat at distinct measured DPI settings. Resizing controls alone does not establish OS scaling coverage. Never run desktop_guest.py directly on the host.

## General browser tasks

Try "Visit example.com in Brave" or "Open https://example.com/ in Edge and verify Example Domain". For supervised agent tasks, browser_page supports inspect, verify, fill and click on accessible controls. Use the exact public URL after redirects. The browser must expose Windows accessibility controls. Inspection and changes require the foreground document. A read-only assertion can match a named browser window without changing focus. Password fields are excluded. For clicks, specify a new visible label expected on the same URL. When the URL changes or focus is lost, check the actual page before retrying any action. A browser launch alone does not verify later steps.
