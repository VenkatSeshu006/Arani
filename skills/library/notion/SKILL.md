---
name: notion
description: Search, read, create, and update Notion pages, databases, and blocks via Notion API or plugin.
tags: [notion, productivity, openclaw-compat]
---

# Notion

Query, read, and update Notion pages, databases, and blocks reliably. Treat live Notion API/MCP responses as the source of truth—never invent page IDs, database schemas, or property values.

## When to use
- Searching a Notion workspace for pages or database entries.
- Reading page content, block trees, or database rows and properties.
- Creating or updating Notion pages, database items, or blocks when requested.

## When NOT to use
- Local Markdown notes (use `obsidian` or direct file tools).
- Tasks where no Notion workspace, integration token, or MCP/plugin connection exists and the user only wants local drafts.

## Core rules
1. **Verify connectivity first.** Confirm an active Notion MCP/plugin connection or `NOTION_API_KEY` before issuing workspace operations.
2. **Inspect schema before writing.** Read the target database's property schema (`properties` types, select options, required title key) before creating or updating rows.
3. **Never fabricate IDs or URLs.** Every `page_id`, `database_id`, `block_id`, and `url` in your report must come directly from a tool or API response.
4. **Gate all writes.** Read/search operations run directly; creating, updating, archiving, or deleting pages/blocks requires explicit user approval of the target and payload.
5. **Verify after writing.** Re-read the created or updated page/database entry (or inspect the HTTP 200 JSON response) to confirm properties and content landed as intended.
6. **Bounded retries.** Max 3 attempts per failed request; never loop blindly on 401/403/404.

## Workflow

### 1. Check Prerequisites
- Check whether Notion MCP/plugin tools are available in the current session, or run `/connect notion` if the integration is disconnected.
- If using the REST API directly (`curl` or Python `requests`/`httpx`), verify `NOTION_API_KEY` is set in the environment (never print or log the token value) and use `Notion-Version: 2022-06-28` (or the workspace's configured API version).

### 2. Discover & Read
- Search by title or filter: call the Notion search endpoint (`POST /v1/search`) or MCP search tool with the user's query.
- For database queries: call `GET /v1/databases/{database_id}` first to inspect property names and types, then `POST /v1/databases/{database_id}/query` with explicit `filter` / `sorts` and pagination (`start_cursor`) if `has_more` is true.
- For page content: call `GET /v1/pages/{page_id}` for properties and `GET /v1/blocks/{block_id}/children` for body blocks.

### 3. Write & Update (After Approval)
- Present the target (`database_id` or `page_id`, title, and exact property/block changes) to the user before mutating anything.
- Create pages with `POST /v1/pages`, update properties with `PATCH /v1/pages/{page_id}`, and append blocks with `PATCH /v1/blocks/{block_id}/children`.
- Respect Notion API block limits (e.g., max 100 children per append request, 2,000-character limit per rich-text object).

### 4. Verify Postcondition
- Confirm the response status (`200`) and returned `id`, `url`, and `last_edited_time`.
- For complex property updates (relations, multi-select, dates), read back the page or query the row to verify the stored values match.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | Search pages, read page properties/blocks, query databases | No approval needed |
| Content write | Create page, append blocks, update non-destructive properties | Confirm target and exact content/properties first |
| High-impact | Archive/delete pages or blocks (`archived: true`), bulk-update database rows | Explicit user approval for the exact scope every time |

- Never expose `NOTION_API_KEY`, OAuth tokens, or unrelated private workspace pages in output.
- Do not modify workspace sharing/permissions or integration settings.

## Failure handling
- **Missing auth / 401 Unauthorized**: Stop and ask the user to run `/connect notion` or configure `NOTION_API_KEY`. Do not retry.
- **403 Forbidden / object not shared**: Explain that the Notion integration lacks access to that specific page or database and needs to be invited/shared in Notion.
- **404 Not Found**: Verify the ID format (32-char UUID) and re-search once; if still missing, report clearly.
- **429 Rate Limited / 5xx**: Retry up to 3 times with backoff, honoring `Retry-After` if provided.
- **400 Validation Error**: Check property type mismatches against `GET /v1/databases/{id}` before retrying (max 3 attempts).

## Report format
- **Goal**: what was requested
- **Actions taken**: numbered list of searches, reads, or approved writes with IDs
- **Verified state**: returned page/database IDs, URLs, property values, or block counts
- **Issues / needs from you**: missing permissions, `/connect notion` needed, or pending write approvals

## Examples

**Good**
> User: "Add a 'Q4 Roadmap' task with status 'In Progress' to my Engineering Tasks database."
> Search finds `Engineering Tasks` (`database_id: ...`) → `GET /v1/databases/...` confirms `Name` (title) and `Status` (status) options → confirm payload with user → `POST /v1/pages` returns HTTP 200 with `id` and `url` → report verified ID and URL.

**Bad**
> Guessing a database ID or assuming the status property is named `"State"` without inspecting the schema, or reporting a page was created when `POST /v1/pages` returned 400.

## Quick checklist
- [ ] Notion MCP connection or `NOTION_API_KEY` verified (token never printed)
- [ ] Database schema / page ID inspected before write
- [ ] User approved write/archive target and payload
- [ ] Response status and returned ID/URL verified
- [ ] Retry count <= 3
