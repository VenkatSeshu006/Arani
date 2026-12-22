---
name: goplaces
description: Search places, addresses, hours, and reviews via the Google Places API and goplaces CLI.
tags: [places, maps, openclaw-compat]
---

# Goplaces

Look up businesses, points of interest, addresses, opening hours, and reviews using the `goplaces` CLI backed by the Google Places API. Keep queries bounded, protect API keys, and report only verified fields returned by the API.

## When to use
- Searching for restaurants, stores, landmarks, or addresses by name, category, or location.
- Fetching verified place details such as street address, phone number, website, opening hours, or rating/reviews.

## When NOT to use
- Turn-by-turn routing, live traffic, or multi-stop navigation (Google Places is for place lookup, not live routing).
- Writing or posting public Google Maps reviews (read-only lookup only).

## Core rules
1. **Verify CLI and API key.** Confirm `goplaces` is installed and `GOOGLE_PLACES_API_KEY` is set without ever printing the key value.
2. **Bound query scope.** Specify location/radius and a small result limit (e.g., 5–10 results) to control API quota and keep output focused.
3. **Never fabricate place details.** Only report hours, phone numbers, addresses, or ratings that actually appear in `goplaces` output; mark missing fields as unavailable.
4. **Disambiguate locations.** If the user says "downtown" or gives a common name without a city, clarify the city/region or ask before running broad lookups.
5. **Bounded retries.** Max 3 attempts on transient network or rate-limit errors, then stop and report.

## Workflow

### 1. Check Prerequisites
- Verify binary: `goplaces --version` (or `goplaces --help`).
- Confirm `GOOGLE_PLACES_API_KEY` is configured in the environment (check presence only, never echo its value).

### 2. Search Places (Read-only)
- Run a scoped text or nearby search:
  - `goplaces search "coffee shops near Austin TX" --limit 5`
- Note each candidate's `place_id`, name, formatted address, and rating.

### 3. Fetch Place Details (if needed)
- When the user needs hours, phone number, website, or reviews, query details by `place_id`:
  - `goplaces details <place_id>`
- Cross-check `business_status` (e.g., `OPERATIONAL` vs `CLOSED_TEMPORARILY` / `CLOSED_PERMANENTLY`).

### 4. Verify & Present
- Summarize only the verified fields returned by `goplaces`. Note if a place is marked closed or if hours were not returned by the API.

## Approval & safety
| Tier | Examples | Gate |
|---|---|---|
| Read-only | `goplaces --version`, `goplaces search`, `goplaces details` | No approval needed |
| High-volume / batch | Running > 10 Place Details queries in a loop (API billing impact) | Confirm scope with user first |

- Never log, echo, or commit `GOOGLE_PLACES_API_KEY`.

## Failure handling
- **Missing `goplaces` binary**: Stop and report that `goplaces` is not installed on `PATH`.
- **Missing or invalid `GOOGLE_PLACES_API_KEY` (`REQUEST_DENIED`)**: Report that the Places API key is missing or restricted and ask the user to configure it locally.
- **Quota / `OVER_QUERY_LIMIT` / timeout**: Retry up to 3 times with brief spacing; if still failing, report the exact API status and stop.
- **Zero results (`ZERO_RESULTS`)**: Report that no matching places were found and suggest broadening the query or location.

## Report format
- **Query**: search terms and location scope used
- **Matches**: name, address, status (`OPERATIONAL`/closed), rating, and requested details (hours/phone/website)
- **Source**: `goplaces` output verified
- **Issues**: missing API key, closed status, or unavailable fields

## Examples

**Good**
> User: "Find 3 highly rated ramen spots in Seattle and check if the top one is open now."
> Checks `goplaces --version` → runs `goplaces search "ramen in Seattle WA" --limit 3` → runs `goplaces details <top_place_id>` → reports the 3 places with verified addresses, ratings, and the top spot's current opening hours and `OPERATIONAL` status.

**Bad**
> Guesses that a restaurant "is probably open until 10pm" without calling `goplaces details`, or prints `$env:GOOGLE_PLACES_API_KEY` to check why a request failed.

## Quick checklist
- [ ] `goplaces` CLI and `GOOGLE_PLACES_API_KEY` presence verified (no key printed)
- [ ] Location/city specified and result count bounded
- [ ] `goplaces details` used before reporting hours/phone/status
- [ ] Missing fields marked unavailable, never guessed
- [ ] Retry count <= 3
