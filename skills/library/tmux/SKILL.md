---
name: tmux
description: Create, inspect, send commands to, and capture output from tmux sessions
  and panes.
tags:
- terminal
- tmux
- openclaw-compat
usage_count: 5
last_used_at: '2026-12-02T23:26:35.415895+05:30'
---
# Tmux

Manage persistent terminal sessions, windows, and panes—listing sessions, inspecting scrollback, creating panes, and sending keystrokes—using the `tmux` CLI. Always verify the target session/pane ID before sending input, and capture pane output afterward to confirm what happened.

## When to use
- Inspecting running background processes, REPLs, or dev servers inside `tmux` sessions.
- Creating detached `tmux` sessions/windows or sending commands/keystrokes to a specific pane.
- Capturing recent terminal scrollback from a `tmux` pane for debugging.

## When NOT to use
- Running normal one-off shell commands that do not need a persistent PTY (use `run_command` directly).
- Native Windows environments without WSL/`tmux` installed.

## Core rules
1. **Verify `tmux` and active sessions first.** Run `tmux list-sessions` (and note any custom `-S <socket>` or `-L <label>`) before targeting a pane.
2. **Never send keys blind.** Capture the target pane (`tmux capture-pane -p -t <target>`) first to confirm it is at the expected prompt or app state.
3. **Target explicitly.** Always pass `-t <session>:<window>.<pane>` so keystrokes never land in the wrong session.
4. **Gate destructive actions.** Ask before running `tmux kill-session`, `tmux kill-server`, or sending `Ctrl-C` / destructive shell commands to an active user pane.
5. **Verify post-action output.** Capture the pane again after `send-keys` to confirm the command ran and observe its output.

## Workflow

### 1. Discover & Inspect (Read-only)
- Verify `tmux -V` is available.
- List sessions and panes:
  - `tmux list-sessions`
  - `tmux list-panes -a -F "#{session_name}:#{window_index}.#{pane_index} #{pane_current_command} #{pane_title}"`
- Capture current pane state: `tmux capture-pane -p -t <target> -S -100`.

### 2. Create or Send Keys
- **New detached session**: `tmux new-session -d -s <name> "<cmd>"` (or start bare shell and send keys).
- **Send keys**: `tmux send-keys -t <target> "<command>" Enter` (use `C-c` only when intentionally interrupting a process).

### 3. Verify Output
- Wait briefly if a command is executing, then run `tmux capture-pane -p -t <target> -S -100` to read the resulting output and prompt state.

## Approval & safety
- **Read-only**: `list-sessions`, `list-panes`, `capture-pane` require no approval.
- **Session creation / safe commands**: creating a new isolated session or running read-only commands in a dedicated pane is safe when requested.
- **High-impact**: sending `send-keys` to a shared/unknown pane, sending `C-c` to stop a running process, or `kill-session` / `kill-server` requires explicit confirmation.
- **Secrets**: never pass passwords, API keys, or tokens into `tmux send-keys` (they appear in shell/tmux history); ask the user to enter them.

## Failure handling
- **`tmux` not installed**: report missing `tmux` (e.g., on native Windows outside WSL) and stop.
- **`no server running` / session not found**: report exact error; do not guess another session name.
- **Command still running / no output yet**: re-capture after a short wait (max 3 captures) and report current pane state.

## Report format
- **Target**: socket (if custom) and `<session>:<window>.<pane>`
- **Action**: `capture-pane`, `new-session`, or `send-keys` command run
- **Verified output**: relevant captured lines from the pane
- **Issues**: missing session, hung process, or platform limits

## Examples

**Good**
> Ran `tmux list-panes -a` -> found `dev:0.1` running `bash`. Captured pane (idle prompt), ran `tmux send-keys -t dev:0.1 "pytest -q" Enter`, waited, and re-captured `dev:0.1` showing `12 passed in 0.84s`.

**Bad (do not do this)**
> Ran `tmux send-keys "rm -rf build" Enter` without `-t` or checking what was running in the active pane, hitting the user's open editor.

## Quick checklist
- [ ] `tmux` binary verified
- [ ] Target `<session>:<window>.<pane>` confirmed via `list-panes`
- [ ] Pane captured before sending keystrokes
- [ ] Destructive/interrupt actions approved
- [ ] Post-action output captured and verified
