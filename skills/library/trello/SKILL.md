---
name: trello
description: Read and manage Trello boards, lists, and cards via the Trello REST API or CLI.
tags: [trello, kanban, openclaw-compat]
---

# Trello

Inspect Trello boards, lists, and cards and perform approved card creation, moves, comments, or updates via the Trello REST API (`https://api.trello.com/1/...`) or a configured Trello CLI/MCP. Always inspect target IDs before mutating and never print credentials.

## When to use
- Listing or searching Trello boards, lists, cards, labels, or members.
- Creating cards, moving cards between lists, adding comments, or updating card fields.

## When NOT to use
- Managing local macOS Things 3 tasks (use `things-mac`).
- Managing GitHub issues/PRs or local workspace files.

## Core rules
1. **Verify credentials first.** Confirm `TRELLO_API_KEY` and `TRELLO_TOKEN` (or a configured Trello CLI/MCP) are present before making requests. If missing, guide the user to connect via `/connect trello` or set the env vars.
2. **Never expose secrets.** Never echo, log, or print `TRELLO_API_KEY` or `TRELLO_TOKEN` in command output, URLs shown to the user, or reports.
3. **Resolve IDs by reading first.** List boards (`GET /1/members/me/boards`), lists (`GET /1/boards/{id}/lists`), and cards (`GET /1/lists/{id}/cards`) to get exact IDs before any write.
4. **Gate writes and deletes.** Creating/moving/updating cards requires user intent; archiving/deleting cards or boards requires explicit confirmation.
5. **Verify API response.** Check HTTP status `200` and confirm the returned card/list `id` and fields.

## Workflow

### 1. Auth & Target Discovery (Read-only)
- Check that `TRELLO_API_KEY` and `TRELLO_TOKEN` are set in the environment (without printing their values).
- Query boards/lists/cards using `curl -sS` (passing auth via query/header in-process without echoing) or Python `urllib`/`requests`:
  - `GET https://api.trello.com/1/members/me/boards?fields=name,id,url`
  - `GET https://api.trello.com/1/boards/{boardId}/lists?fields=name,id`
  - `GET https://api.trello.com/1/lists/{listId}/cards?fields=name,id,idList,due,labels`

### 2. Execute Approved Write
- **Create card**: `POST /1/cards` with `idList`, `name`, and optional `desc`, `due`.
- **Move / update card**: `PUT /1/cards/{cardId}` with `idList` or updated fields.
- **Add comment**: `POST /1/cards/{cardId}/actions/comments` with `text`.

### 3. Verify Mutation
- Confirm HTTP 200 and inspect the returned JSON (`id`, `name`, `idList`, `shortUrl`).

## Approval & safety
- **Read-only**: reading boards, lists, cards, and checklists requires no approval.
- **Create / move / comment**: proceed when explicitly requested with clear target board/list/card; confirm if multiple boards/lists match.
- **Delete / archive / bulk edit**: always require explicit user approval before calling `DELETE` or `closed=true`.
- **Credential hygiene**: never expose raw credentials or tokens in responses or logs.

## Failure handling
- **Missing credentials**: prompt the user to run `/connect trello` or set `TRELLO_API_KEY` and `TRELLO_TOKEN`; do not fabricate board data.
- **401 Unauthorized / 403 Forbidden**: report that the Trello token is invalid, expired, or lacks write scope; stop immediately.
- **429 Rate Limit / 5xx**: retry up to 3 times with brief backoff, then report the HTTP status.

## Report format
- **Board / List**: name and ID
- **Action**: read or write endpoint executed
- **Verified result**: card/list IDs, titles, and `shortUrl` (never credentials)
- **Issues**: missing auth, ambiguous names, or API errors

## Examples

**Good**
> Confirmed `TRELLO_API_KEY` and `TRELLO_TOKEN` are set. Listed boards -> found `Sprint 12` (`id: 65a1...`), list `To Do` (`id: 65a2...`). Created card `"Fix OAuth callback"` (`id: 65a9...`, `shortUrl: https://trello.com/c/...`) and verified HTTP 200.

**Bad (do not do this)**
> Printed the full `curl` URL containing `key=...&token=...` in the response, or guessed `listId` without querying the board first.

## Quick checklist
- [ ] `TRELLO_API_KEY` and `TRELLO_TOKEN` verified (never printed)
- [ ] Board, list, and card IDs resolved via read API
- [ ] Destructive/bulk actions explicitly approved
- [ ] HTTP 200 and returned `id`/`shortUrl` verified
