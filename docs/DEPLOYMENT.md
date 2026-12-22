# Local Windows Deployment and Release Plan

## Deployment target

The first supported deployment target is one user running Arani on their own Windows machine. Arani, its model endpoint, workspace, memory, and task history remain local. The API/UI must stay bound to loopback; this is not a LAN service or a hosted deployment.

No signed installer or portable release bundle is currently qualified. The documented scripts start a checkout, Python environment, and Vite development preview; they are not a production installer. Do not distribute this checkout as a production-ready release until the gates below pass.

## Current runtime surfaces

| Component | Current entry point | Bind/requirement |
|---|---|---|
| CLI | `arani.py` | Python 3.13 environment; Foundry Local for model-backed work |
| FastAPI gateway | `run_api.py` | `127.0.0.1:8765`; do not expose to the LAN |
| Desktop preview | `Start-Arani-UI.ps1` / `Stop-Arani-UI.ps1` | Vite at `127.0.0.1:5173`, unified `api.app:app` backend at `127.0.0.1:8765`; Node.js and installed desktop dependencies |
| Local inference | Foundry Local | configured loopback endpoint, normally `127.0.0.1:64733`; model IDs in `config.yaml` |

Both `run_api.py` and `Start-Arani-UI.ps1` run the unified `api.app:app` FastAPI gateway on `127.0.0.1:8765` (reusing an existing `api.app:app` listener if already running). Legacy `ui/server.py` is retained only for existing UI unit tests.

## Current checkout setup (development and internal testing only)

UV is the only supported Python dependency manager for the project. `pyproject.toml` declares direct dependencies, `.python-version` selects Python 3.13, and the committed `uv.lock` pins the complete resolution. `requirements.txt` is not used.

From a trusted Arani checkout in PowerShell:

```powershell
uv sync --locked
Push-Location desktop
npm ci
Pop-Location
```

Run project commands through `uv run` so they use the synchronized project environment, for example `uv run arani.py`, `uv run run_api.py`, and `uv run python -m pytest -q`. `uv sync --locked` fails rather than changing the dependency resolution when the lockfile is stale.

Configure Foundry Local separately and load the configured chat, task, and embedding models. Arani does not include model weights; check each model's license and local hardware requirements before selecting or redistributing it. Keep model endpoints on loopback and do not put credentials in `config.yaml`, task prompts, or logs.

Start the CLI with `uv run arani.py`. Start the desktop preview with `.\Start-Arani-UI.ps1` and stop it with `.\Stop-Arani-UI.ps1`. The CLI command uses UV's project environment. The preview path is for development/internal acceptance and is not an installed desktop package.

## Release and rollout stages

### 1. Prepare a candidate

- Select a reviewed commit and create a versioned release tag only after code review and CI pass.
- Record the supported Windows and Python versions, desktop Node version, Foundry Local version, model IDs, and required runtime capabilities.
- Generate a dependency inventory and check direct/transitive dependency licenses and known vulnerabilities. Do not redistribute model weights or third-party assets without rights.
- Preserve the source revision, `pyproject.toml`, `uv.lock`, release notes, and SHA-256 checksums with the candidate.

### 2. Verify in a clean staging profile

- Use a clean Windows profile or disposable VM with no Arani data, prior `.venv`, cached packages, or preexisting firewall rules; install with `uv sync --locked`.
- Install from the documented release artifact, configure a new workspace, and start/stop Arani using the documented entry point.
- Verify health, local model discovery, a simple chat, a file task, an artifact creation/read-back task, a cancelled task, and a bounded desktop task against a disposable application.
- Confirm each generated artifact has the requested content, the task timeline records evidence, and failures remain failures or `needs_review`.
- Verify restart recovery, backup/restore, and that install/update/uninstall do not remove or overwrite user workspace, memory, or task history without explicit consent.

### 3. Verify offline and local security behavior

- Confirm API and UI listeners are reachable only through loopback and that no launcher binds to `0.0.0.0` or a LAN interface.
- The required release boundary is stricter than the legacy scripts: deny all non-loopback IPv4/IPv6 egress from Arani and every launched child process, including public, private, and special-use destinations; preserve only the required local Foundry/UI loopback traffic.
- Verify `security.allow_network: false` disables Arani-managed web/research features. This application setting is not a host-wide block on public Internet traffic.
- The legacy `CREATE_ARANI_EGRESS_FIREWALL.ps1` rules target one executable and selected ranges; they do not block public Internet access or cover arbitrary child processes. The legacy verifier only inspects that limited rule set.
- `TEST_ARANI_NETWORK_ISOLATION.ps1` now requires baseline-reachable public/private IPv4/IPv6 TCP endpoints, probes the protected Python process and one PowerShell child, and checks live Foundry/UI loopback. It deliberately exits with status 2 after successful probes because those probes do not prove containment of every possible descendant.
- The current egress acceptance is **not passed**: prior probes reached a private gateway from protected Arani Python and Chromium. The new baseline-comparison script has not been run with known-reachable endpoints and cannot independently certify arbitrary descendants. Until an OS-enforced process-tree boundary is selected, validated against Arani's desktop automation and file access, and accepted, do not claim offline isolation or enable unattended/network workflows.
- Microsoft documents [MSIX AppContainer](https://learn.microsoft.com/en-us/windows/msix/msix-container) as a restricted container inherited by child processes. However, Microsoft's [AppContainer security documentation](https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer) also states that AppContainer processes are isolated from other applications' processes and windows. This conflicts with Arani's screen capture, simulated input, and Win32 window automation; do not select AppContainer for the full Arani runtime unless an actual packaged prototype passes desktop, workspace, Foundry loopback, and process-tree tests.
- A full-trust MSIX package with package-scoped Windows Firewall rules is an alternative to investigate, not an accepted design. Prove that the package identity applies to every relevant child, that policy denies all non-loopback IPv4/IPv6 and supported transports while preserving only required loopback, that rule precedence cannot be bypassed, and that unrelated applications remain unaffected. Record whether installing/enforcing the rule requires elevation on every supported Windows version. Do not ship or claim containment until this is demonstrated.
- Perform privileged containment experiments on a disposable, elevated Windows acceptance VM with a restorable snapshot. Do not change machine-wide firewall policy on a daily-use workstation; validate that unrelated applications retain connectivity as a positive control.
- Origin checks protect browser mutation requests from untrusted origins; they are not authentication and do not protect against another local process running as the same Windows user. Never expose the local API to a shared network.

### 4. Build a distribution artifact

The release target is a **signed per-user Windows installer**. No production installer is currently qualified. An unsigned build may be used for internal acceptance only; it is not a production distribution. Verify:

- The package contains only the isolated Arani runtime and required production frontend assets; model weights, secrets, databases, and user workspace are kept outside the package.
- The install location is user-writable where appropriate, while executable and update paths cannot be replaced by untrusted workspace content.
- Upgrade preserves user data and validates configuration; rollback returns both application code and data to a compatible state.
- Uninstall removes application files but retains user data unless the user separately confirms data removal.
- The installer and shipped PowerShell scripts are signed and signature verification is part of acceptance. The preferred option is Azure Artifact Signing through its official GitHub Actions integration with GitHub OIDC, a protected release workflow, and certificate-profile-scoped signer permissions, subject to account eligibility and identity validation. Do not store a long-lived signing credential or exportable private key in the repository or workflow secrets. Timestamp signatures and verify the resulting Authenticode chain and signatures. See Microsoft's [Artifact Signing integration setup](https://learn.microsoft.com/en-us/azure/artifact-signing/how-to-signing-integrations) and the [official Azure GitHub Action](https://github.com/Azure/artifact-signing-action). Obtain authorization before provisioning any paid signing service. If a trusted managed signer is unavailable, production distribution remains blocked; unsigned artifacts are internal-only.
- A release checksum and versioned, reproducible artifact are published. Do not add an auto-updater until signature verification, rollback, and migration behavior are tested.

### 5. Upgrade and rollback procedure

1. Stop Arani and confirm the CLI/API/UI/scheduler processes have exited.
2. Back up `config.yaml`, `data/`, `memory/`, and the configured workspace to a separate local location. Preserve SQLite database files together; take the backup after shutdown.
3. Install or check out the new pinned release. Recreate/update Python and desktop dependencies from the release manifests.
4. Validate configuration, start Foundry Local and required models, then run health and the release smoke tests.
5. If startup, migration, or smoke checks fail, stop Arani and restore the previous application revision plus its matching backup. Do not attempt to replay interrupted external side effects.
6. Record the failure and keep the prior release available until the new candidate passes acceptance.

No automatic data migration or unattended update is considered safe until that exact migration/rollback path has dedicated tests.

## CI and release evidence

The CI workflow should run on Windows with the declared Python version and perform:

1. Install UV, then install dependencies with `uv sync --locked` from `pyproject.toml` and `uv.lock`; cache against `uv.lock`.
2. Full `pytest` suite.
3. Desktop `npm ci`, lint, TypeScript check, and production build.
4. Packaging smoke tests when a distribution artifact exists.

CI does not prove Windows Firewall enforcement, clean-machine setup, model availability, installer signing, human-visible desktop behavior, or live inference quality. Those remain manual release acceptance items with recorded evidence. See [Operations](OPERATIONS.md) for current limits and [Phase Status](PHASE_STATUS.md) for the go/no-go state.

## Go/no-go checklist

A release is blocked until every item is evidenced:

- [ ] Clean supported Windows setup and install/uninstall behavior pass.
- [ ] Python and desktop checks pass from a clean environment.
- [ ] Local Foundry endpoint/model health and offline operation pass.
- [ ] OS-enforced egress tests prove all non-loopback IPv4/IPv6 traffic is blocked for Arani and its entire process tree, while required Foundry/UI loopback succeeds; unrelated Windows applications retain network access.
- [ ] API/UI listeners remain loopback-only; local origin checks are not misrepresented as authentication.
- [ ] Persistence, restart recovery, backup/restore, and upgrade rollback pass.
- [ ] Artifact content/read-back, desktop postcondition, approvals, and cancellation acceptance pass.
- [ ] Dependency/license review and release checksums are recorded; signed installer and PowerShell scripts are verified.
- [ ] Documentation and release notes match the tested artifact and known limitations.

