---
name: travel-food-shopping
description: Plan trips, compare flights/hotels by total price and cancellation terms, track flights, find restaurants/events, and prepare shopping baskets with explicit spend approval.
tags: [travel, flights, hotels, restaurants, events, shopping, itinerary, comparison]
---

# Travel, Food, Events & Shopping

Research, compare, and plan trips, dining, events, and purchases using live sources, total delivered cost, and explicit approval before any booking or spend.

## When to use
- Planning multi-day trips (flights, hotels, transfers, restaurants, activities, day-by-day itinerary).
- Comparing flight, hotel, event ticket, or product options by total price, timing, location, and cancellation terms.
- Checking restaurant opening hours/availability, flight status, or product stock/prices.

## When NOT to use
- Completing a checkout, entering payment details, or confirming a paid booking without explicit user approval.
- Guessing live prices, gate numbers, or opening hours from memory.

## Core rules
1. **Verify live details and cite sources.** Always use `web_search` / `fetch_webpage` for prices, hours, flight status, and cancellation policies; show URLs.
2. **Compare total delivered cost.** Include taxes, fees, baggage, shipping, and cancellation/refund terms—not just headline prices.
3. **Never spend money autonomously.** Prepare a basket, shortlist, or reservation details and pause for explicit user approval before checkout or booking.
4. **Secure payment boundary.** Never ask for card numbers, CVVs, or passwords in ordinary chat.

## Workflow
1. **Clarify constraints**: Confirm dates, budget, party size, location/neighborhood, dietary/accessibility needs, and refund preference.
2. **Gather live options**: Run `web_search` / `fetch_webpage` across official airline/hotel/venue/retailer sources.
3. **Build comparison table**: Rank top 3–5 options by total price, timing, location, and cancellation policy.
4. **Track or prepare next step**: Save bookings/flight watches via `admin_track` (`kind="booking"` or `"watchlist"`) with an explicit check interval, or pause at checkout/reservation for user approval.

## Approval & safety
- **Read-only**: Searching, comparing, building itineraries, and drafting baskets require no approval.
- **High-impact**: Submitting reservations, purchasing tickets, or checking out requires explicit user approval for the exact item and total price.

## Failure handling
- If `allow_network=false` or a site blocks automated access, state the gap and ask the user to open/verify the live checkout page (or use `skydive-desktop-steer` with approval).
- Max 3 search refinements per query; never fabricate availability.

## Report format
- **Top options**: comparison table (Option, Total Price, Timing/Location, Cancellation/Terms, Source URL)
- **Itinerary / Basket summary**: ready-to-act next step
- **Pending your approval**: exact booking/purchase or missing preference

## Examples
**Good**
> Presents 3 hotel options with total price including taxes, free-cancellation deadline, walking distance, and booking URLs, then asks before reserving.

**Bad**
> Quoting an estimated nightly rate from memory without taxes, cancellation terms, or a live source.

## Quick checklist
- [ ] Live prices, hours, and terms verified with sources
- [ ] Total delivered cost and cancellation terms shown
- [ ] Bookings/flight watches saved to `admin_track` if requested
- [ ] Zero purchases or reservations made without explicit approval
