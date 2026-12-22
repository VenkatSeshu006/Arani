---
name: xurl
description: Query and post to the X (Twitter) v2 API with OAuth handling via the xurl CLI.
tags: [x-api, twitter, openclaw-compat]
---

# Xurl

Interact with X (Twitter) API v2 endpoints—reading posts, timelines, search results, and user profiles, or performing approved posts/actions—using the `xurl` CLI. Verify authentication before querying, gate every public write action, and never expose OAuth credentials.

## When to use
- Querying X API v2 endpoints (posts, user lookup, timelines, search, followers) via `xurl`.
- Publishing, replying to, liking, or deleting a post on X when explicitly requested and approved.

## When NOT to use
- Scraping X web pages via headless browsers to bypass API limits.
- General web article summarization (use `summarize`).

## Core rules
1. **Verify `xurl` and auth first.** Confirm `xurl` is installed (`xurl --help` / `which xurl`) and OAuth/bearer credentials are configured (e.g., `xurl auth status` or `/connect xurl` if unconfigured).
2. **Never expose secrets.** Never print bearer tokens, OAuth client secrets, or access tokens in logs or responses.
3. **Read-only by default.** Perform `GET` queries freely when requested; never post, reply, repost, follow, DM, or delete without explicit user approval of the exact content/target.
4. **Verify API response.** Check HTTP status and returned JSON (`data.id`, `errors`) before reporting success.
5. **Bounded retries.** Max 3 attempts on transient network/5xx errors; stop immediately on `401`/`403` auth errors or `429` rate limits.

## Workflow

### 1. Preflight & Auth Check
- Verify `xurl` is on `PATH` and check configured auth/account state (`xurl auth status` or `xurl whoami` per `xurl --help`).
- If unauthenticated, guide the user to authenticate via `xurl auth` or `/connect xurl`—do not handle raw passwords.

### 2. Read Query (Read-only)
- Execute `GET` requests against X v2 endpoints, e.g.:
  - `xurl /2/users/by/username/<handle>`
  - `xurl /2/tweets/search/recent?query=<encoded_query>`
- Inspect the JSON `data` and `meta` fields.

### 3. Approved Write Action (When Requested)
- Show the exact post text, reply target ID, or action to the user and obtain explicit approval.
- Execute the `POST` / `DELETE` command, e.g.:
  - `xurl -X POST /2/tweets -d '{"text":"..."}'`
- Verify the returned `data.id` (or `data.deleted: true`).

## Approval & safety
- **Read-only**: `GET` requests for public posts, profiles, and search require no approval.
- **Public write / social actions**: posting, replying, reposting, liking, following, sending DMs, or deleting posts ALWAYS require explicit user approval with exact text/target shown first.
- **Credentials**: never echo tokens or `.xurl` config secrets.

## Failure handling
- **`xurl` not installed**: report missing binary and stop.
- **401 / 403 / missing OAuth scope**: report the exact auth/tier error (e.g., X API Free vs Basic tier endpoint restriction) without retrying.
- **429 Rate Limit**: report the rate-limit headers/reset window and stop; do not loop.

## Report format
- **Endpoint / Command**: `xurl` method and path (credentials redacted)
- **Status**: HTTP status / API result
- **Verified data**: returned tweet/user IDs, counts, or text
- **Issues**: auth, tier limits, or rate-limit errors if any

## Examples

**Good**
> Confirmed `xurl` installed and authenticated. Queried `xurl /2/users/by/username/OpenAI` -> HTTP 200, returned user `id` and `name`. For user's post request, showed exact draft text, received approval, ran `POST /2/tweets`, and verified returned `data.id`.

**Bad (do not do this)**
> Immediately posted a tweet on the user's behalf without showing the exact text for approval, or dumped the bearer token in the output.

## Quick checklist
- [ ] `xurl` CLI and auth status verified
- [ ] No tokens or secrets printed
- [ ] Exact text/target approved before any write/delete
- [ ] API response status and `data.id` verified
