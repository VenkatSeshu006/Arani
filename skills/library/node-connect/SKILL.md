---
name: node-connect
description: Connect to, inspect, and manage paired remote or local compute nodes
  and device capabilities.
tags:
- nodes
- networking
- openclaw-compat
usage_count: 2
last_used_at: '2026-12-07T21:03:18.078694+05:30'
---

# Node Connect

Discover, inspect, and interact with paired local or remote compute nodes and companion devices using configured node CLI/gateway tools. Read-only status and capability checks run freely; pairing, unpairing, or executing remote commands on a node requires explicit user approval.

## When to use
- Listing paired nodes, checking online/heartbeat status, or inspecting advertised device capabilities.
- Pairing a new companion node or running an approved remote action/command on a connected node.

## When NOT to use
- Debugging a local Node.js JavaScript process with V8 inspector breakpoints (use `node-inspect-debugger`).
- Local host firewall/port security audits unrelated to paired nodes (use `healthcheck`).

## Core rules
1. **Verify gateway and node status first.** Confirm the local node daemon/gateway is reachable and list paired nodes before targeting a node ID.
2. **Never invent node IDs or capabilities.** Only target nodes and capabilities observed in the live node inventory.
3. **Gate pairing and remote execution.** Pairing/unpairing nodes, changing node permissions, or executing commands on a remote node require explicit user approval with the exact node name and command.
4. **Protect node tokens and keys.** Never print, log, or echo pairing tokens, device secrets, or SSH/TLS private keys.
5. **Verify remote results.** Confirm the node acknowledged or returned the expected output; never assume a remote command succeeded if the connection dropped.
6. **Bounded retries.** Max 3 attempts on transient connection or heartbeat timeouts, then stop and report.

## Workflow

### 1. Check Gateway & Node Inventory (Read-only)
- Verify the node CLI/gateway is available and running.
- List paired nodes and their current status (online/offline, last seen, capabilities).
- If no nodes are paired or the gateway is down, report the exact status and stop.

### 2. Inspect Target Node
- Confirm the target node is `online` and supports the requested capability (e.g., shell, media, sensor, display).
- If multiple nodes match a partial name, ask the user which exact node ID to target.

### 3. Approve & Execute
- For read-only capability queries (e.g., battery/status/version), execute and report.
- For pairing, unpairing, config changes, or remote command execution, present:
  - Target node name/ID
  - Exact command or pairing action
  - Expected impact
- Wait for explicit user approval, then execute.

### 4. Verify Postcondition
- Check the returned exit status/output from the node, or re-query node status after pairing/unpairing to confirm the new state.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Listing nodes, checking online status, querying capabilities | No approval needed |
| Remote execution / pairing | Pairing/unpairing a node, running remote commands, changing node config | Explicit user approval with exact node ID and action |

- Never attempt to bypass pairing approval, TLS verification, or node auth tokens.

## Failure handling
- **Gateway / daemon not running**: Report that the node gateway is offline and ask the user before starting or restarting background daemons.
- **Node offline / unreachable**: Retry connection check up to 3 times; if still offline, report last-seen status and stop.
- **Auth / pairing token rejected**: Report the auth failure and ask the user to re-pair or refresh credentials; never print existing tokens.

## Report format
- **Gateway status**: reachable/offline
- **Target node**: node name/ID and online state
- **Actions taken**: status queries or approved remote actions
- **Verified result**: observed output or updated pairing state
- **Issues / needs**: offline nodes, missing capabilities, or pending approvals

## Examples

**Good**
> User: "Check if `mac-mini-node` is online and run `uptime` on it."
> Lists nodes → confirms `mac-mini-node` is online with shell capability → asks user: "Approve running `uptime` on `mac-mini-node`?" → user approves → executes `uptime` on `mac-mini-node` → reports observed uptime output.

**Bad**
> Executes a remote command on `mac-mini-node` without checking if it is online or asking approval, or prints the node's pairing token in the response.

## Quick checklist
- [ ] Node gateway/CLI availability verified
- [ ] Target node ID and online status confirmed
- [ ] No pairing tokens or private keys printed
- [ ] Explicit approval obtained for pairing or remote execution
- [ ] Post-action output or state verified
- [ ] Retry count <= 3
