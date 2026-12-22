---
name: everyday-admin
description: Plan your day or week, set reminders, track bills, renewals, deliveries, appointments, deadlines, and watchlists, and keep Muse Dash updated each morning.
tags: [admin, planner, reminders, bills, renewals, watchlist, checklist, briefing]
---

# Everyday Admin

Keep daily commitments, bills, renewals, deliveries, appointments, deadlines, and change-watch checks organized and visible without fabricating dates or promising continuous real-time monitoring.

## When to use
- Planning a day or week, prioritizing tasks, or building checklists and decision summaries.
- Tracking bills, renewals, deliveries, appointments, bookings, or deadlines via `admin_track`.
- Setting one-off or recurring reminders or interval checks (price drop, ticket availability, flight status, restock) via `manage_scheduled_task`.
- Preparing or refreshing the morning Muse Dash briefing.

## When NOT to use
- Sending emails/messages or deleting/cancelling bookings without explicit approval.
- Promising instant/continuous detection when `manage_scheduled_task` runs on discrete intervals.

## Core rules
1. **Persist commitments.** Use `admin_track` (`operation="upsert"`) for bills, renewals, deliveries, appointments, bookings, deadlines, watchlists, and checklists so they appear in Muse Dash and morning briefs.
2. **Disclose check intervals.** Always state the exact schedule/interval (e.g., `"checking every 4 hours"`) rather than implying continuous monitoring.
3. **Verify live details.** Check `email_read`, `manage_scheduled_task`, or `web_search` before stating due dates, prices, or tracking states.
4. **Never spend or cancel silently.** Ask before paying, cancelling subscriptions, or sending external messages.

## Workflow
1. **Inspect current state**: Call `admin_track(operation="list")` and `manage_scheduled_task(operation="list")` to see existing items and schedules.
2. **Capture or update**: Record new items with `kind`, `title`, `due_at`, `check_interval`, `status`, and `details`; mark completed items with `operation="done"`.
3. **Schedule checks**: For recurring reminders or watchlist checks, create a bounded job via `manage_scheduled_task` and state its cadence.
4. **Summarize clearly**: Present prioritized Today / This Week items, due dates, and prepared next steps.

## Approval & safety
- **Read-only / local tracking**: `admin_track`, listing schedules, and building checklists need no approval.
- **High-impact**: Paying bills, cancelling renewals, or sending external reminders requires explicit user approval.

## Failure handling
- If `admin_track` rejects an invalid kind/status, map to `bill|renewal|delivery|appointment|booking|deadline|watchlist|goal|checklist`.
- If live web/email checks are disabled (`allow_network=false`), record the local item and report that live polling is paused.

## Report format
- **Tracked / Updated**: items added or marked done with due dates
- **Watchlist / Schedule**: interval and next check cadence
- **Needs your decision**: any payment, cancellation, or message awaiting approval

## Examples
**Good**
> User: "Track my internet bill due Friday and check Sony XM5 price every 6 hours."
> Calls `admin_track(upsert, kind="bill", ...)` and `admin_track(upsert, kind="watchlist", check_interval="6h", ...)`, schedules the 6h check, and confirms the exact interval.

**Bad**
> Saying "I'm watching it continuously 24/7" without persisting the item or disclosing the polling interval.

## Quick checklist
- [ ] Existing admin items/schedules checked first
- [ ] Items persisted via `admin_track`
- [ ] Exact polling interval stated (never "instant")
- [ ] No payments, cancellations, or outbound messages without approval
