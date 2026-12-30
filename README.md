# Arani

[Apache-2.0 license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

This public source snapshot excludes personal memory, local logs, prospect data and private Office templates. Use a fresh virtual environment and review the configuration before enabling network access.

Arani is a local-first assistant for chat, engineering tasks, workspace files, and bounded desktop automation. The current release target is a single Windows user running Arani locally with Foundry Local. Local execution and storage are the default; remote inference and network features are optional and must be explicitly configured.

## Choosing skills in the terminal

Ask “What can you do for me?” for examples based on the registered tools, or type `/skills` to browse installed guides. Try `/skills match analyze sales.csv` to preview up to two guide candidates and the task lane without executing anything. Use `/skills data-analyst` to look up the guide.

The preview shows the task route. General questions, reminders and other built-in shortcuts may be answered before the task runtime runs. Small models get one matching guide. A guide does not enable tools, connect accounts or grant permissions.

## Optional integrations on Windows

A fresh clone includes the adapters. To install their separate runtimes, use Git, uv and Node.js 24 with npm. From the repository root, run the following command with just the integrations you want.

~~~powershell
uv sync --locked
uv run --locked python tools/setup_integrations.py Scout astryx-cli bla-agents open-higgsfield
uv run --locked python arani.py doctor
~~~

The command downloads third-party code. Scout and OpenHiggsfield use pinned Git revisions. Scout installs its own Python dependencies. OpenHiggsfield resolves npm dependencies on first setup because its upstream checkout has no npm lockfile. Astryx and BLA use pinned CLI versions. Setup leaves npm lifecycle scripts disabled. The Studio catalog works locally. A running Studio web server and paid generation are separate capabilities.

Network access and MCP start disabled. To enable online tools, change the existing `security.allow_network` setting in your local `config.yaml` to `true`. Review each enabled server before separately enabling `mcp.enabled`. Keep personal credentials in ignored local environment files. Reauthorize accounts as needed. Never commit your local configuration changes, memory or tokens.

## Scout profile lookups

In terminal chat, try “Show me the GitHub profile for @octocat”, “Look up @octocat on GitHub” or a supported profile URL. Arani uses the registered Scout plugin directly for one public profile. Repository links and general searches keep their normal routes.

Scout requires network access, the enabled plugin and the [upstream checkout](https://github.com/kiryano/Scout) in `integrations/Scout` with its own .venv and requirements installed. LinkedIn requires a configured LINKEDIN_COOKIE. Sites may rate-limit requests.

## Status

Arani is under active development and is **not yet qualified as production-ready**. The full local release gates, including Windows egress acceptance and clean-machine installation, must pass before that claim is made. See [production status](docs/PHASE_STATUS.md) and the [local deployment plan](docs/DEPLOYMENT.md).

## Start Arani

Requirements: Windows, UV and Python 3.13 (tested), Foundry Local with the configured models loaded. For the desktop preview, install the Node.js version required by the pinned desktop dependencies.

`pyproject.toml` is the authoritative Python dependency manifest and `uv.lock` is the locked resolution. Do not install project dependencies from a separate requirements file.

From the repository root, sync the locked environment and start the interactive terminal assistant:

```powershell
uv sync --locked
uv run arani.py
```

Configure Foundry Local using [config.yaml](config.yaml). The configured model endpoint must stay on loopback. The desktop preview setup and stop commands are in [Operations](docs/OPERATIONS.md).

For distribution, build the desktop first and run `uv run --locked python tools/package_release.py release/arani.zip --wheel` from a Git checkout. This stages the reviewed source archive and desktop assets in the wheel. A plain `uv build` packages only the development launcher. Install the release wheel into a dedicated writable environment with Python 3.13 and UV.

After installing UV and running `uv sync --locked`, install the per-user `arani` command for PowerShell terminals by running `\.\Install-Arani-Command.ps1` from this repository, then use:

```powershell
arani ui
arani stop
arani chat
```

`arani ui` synchronizes the locked Python environment and starts the local UI/backend; `arani stop` stops those services; `arani chat` synchronizes and opens the terminal assistant. These wrappers require UV on `PATH` and do not substitute a system Python interpreter. Use `arani ui -NoBrowser` to start the UI without opening a browser. The installer adds only its dedicated command folder to the current Windows user's `PATH`; use `.\Install-Arani-Command.ps1 -Uninstall` to remove it. Rerun the installer if you move the repository checkout.

## What Arani supports

- Conversation and supervised multi-step task execution through the Arani gateway and agents.
- Foundry Local by default. Use `/cloud on` to allow configured cloud inference for this terminal session and `/cloud off` to disable it. See [network and account settings](docs/OPERATIONS.md#browser-and-service-access).
- Workspace-file tools rooted in the configured workspace.
- Bounded Windows desktop automation (`ApplicationLauncher`, `WindowManager`, and the `skydive-desktop-steer` Capture → Locate → Annotate → Approve → Execute → Verify loop) plus native Windows `System.Speech` TTS/STT, independent of any browser.
- Universal service onboarding (`/connect <service>` and natural-language setup for Gmail/IMAP/SMTP, Notion, GitHub, Linear, Zapier MCP, and web-assisted lookup for other services).
- Direct SMTP email delivery (`email_send` tool and `EmailChannelAdapter` over `STARTTLS`/`SMTP_SSL`).
- Task/event persistence, CRM contacts/deals/activities, Canvas rendering, and local history/memory.
- Plugin, MCP, and 67 structured skill guides in `skills/library/` with explicit review and approval boundaries.

Capabilities have limits; see [Operations](docs/OPERATIONS.md) before enabling unattended work or integrations. The API binds to loopback and is intended for local use, not LAN exposure or multi-user hosting. Origin checks are browser cross-site protections, not authentication.

## Project layout

```text
agents/       orchestration and specialist agents
api/          local FastAPI gateway and contracts
core/         routing, execution, and shared runtime
desktop/      React + TypeScript local interface
integrations/ plugin, MCP, and other integration code
memory/       local memory implementation
security/     Windows egress and security acceptance scripts
skills/       local skill library and loader
tests/        unit, integration, and acceptance tests
tools/        bounded tool implementations
ui/           local desktop UI backend and session store
```

## Documentation

- [Documentation index](docs/README.md)
- [Operations and safety limits](docs/OPERATIONS.md)
- [Local Windows deployment plan](docs/DEPLOYMENT.md)
- [Current architecture](docs/ARCHITECTURE.md)
- [Production/release status](docs/PHASE_STATUS.md)
- [API guide](api/README.md)
- [Desktop guide](desktop/README.md)

## Test and build

```powershell
uv sync --locked
uv run python -m pytest -q
Push-Location desktop
npm ci
npm run lint
npm run build
Pop-Location
```

The GitHub Actions workflow runs the Python suite and desktop lint/build on Windows. Use `uv sync --locked` after changing `pyproject.toml`, then commit the corresponding `uv.lock` update. `requirements.txt` is not used; `pyproject.toml` and `uv.lock` are the sole project dependency source. Firewall, clean-machine installation, local-model availability, and real desktop interaction require separate local acceptance and are not proven by CI.

## Local lessons and web results

Ask "What lessons did you learn so far?" or use /harness in the CLI. Local recall reads the current installation's data/harness_library entries directly. These are recorded task lessons. Chat history and personal preferences have separate storage. Keep this directory private when moving an installation.

News requests use dated articles from the past week. A request for today distinguishes earlier reports from same-day coverage. Sparse legislative searches can retry with the country name from the system locale. If results are missing or a today request only returns older stories, Arani tries Google News RSS and labels feed-only headlines. For direct publisher links, the leading article is fetched directly and can be rendered if needed. Web research requires both security.allow_network and security.web_research_enabled.

The render_webpage tool defaults to auto. On Windows it prefers a detected BrowserOS neo installation under BrowserClaw/Application or BrowserOS/Application and uses a temporary Playwright session. It falls back to Chromium if BrowserOS is absent or fails to launch. Explicit choices are browseros, chromium, firefox and obscura. No personal browser login or MCP access is required. Restart an already running Arani backend after code updates.

## Verified Work Mode (Default OFF)

Set `verified_work.enabled: true` in `config.yaml` to require verbatim quote recording (`record_fact`), pure-code finish-gate checks (`submit_result`), pause/resume checkpoints (`arani resume <task_id>`), and human `deliverable_signoff` before writing deliverables. Note: this performs structural and evidence checks only, not semantic proof. Release status remains **supervised-local only**.
