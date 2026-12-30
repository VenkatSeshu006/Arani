# Arani Documentation

These are the current operator and release documents for Arani. Historical plans and superseded completion reports are not release evidence.

## Start here

- [Assistant workflows](assistant-workflows.md) covers reminders, local controls, verification and undo.
- [Windows desktop](../native/arani-desktop/README.md) explains the native panels and build commands.
- [Development milestones](MILESTONES.md)

- [Operations](OPERATIONS.md) — local setup, supported workflows, approvals, privacy/network behavior, troubleshooting, and known limits.
- [Local Windows deployment plan](DEPLOYMENT.md) — staging, installation, upgrades/rollback, distribution, security acceptance, and release gates.
- [Architecture](ARCHITECTURE.md) — current request paths, model boundary, tools/approval, persistence, and local security limits.
- [Production status](PHASE_STATUS.md) — verified state, blockers, and remaining acceptance.
- [API guide](../api/README.md) — local API routes and development guidance.
- [Desktop guide](../desktop/README.md) — local desktop UI setup and task/event behavior.

## Safety and support boundaries

Arani targets a single local Windows user. It is not a hosted or multi-user service. Keep API/UI listeners on loopback; CORS and origin checks are not authentication. Offline and firewall behavior must be verified at runtime, not inferred from configuration.

Foundry Local is the default. Cloud inference is optional. Web research and selected remote MCP servers are enabled in the checked configuration even with cloud inference off.

## Evidence and optional evaluations

- [22 December build qualification](BUILD_QUALIFICATION_20261222.md) covers benchmarks, authentication, rendering and regression checks.
- [21 December capability review](CAPABILITY_REVIEW_20261221.md) records earlier crawler comparisons and coding trials.
- [Glimmer evaluation](GLIMMER_EVALUATION.md) describes an optional model experiment. Arani has not adopted this model.

[Windows installation, signing, upgrades and rollback](WINDOWS_INSTALL.md)
