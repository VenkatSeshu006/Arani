---
name: weather
description: Fetch current weather conditions and multi-day forecasts for a location
  via wttr.in or Open-Meteo.
tags:
- weather
- forecast
- openclaw-compat
usage_count: 4
last_used_at: '2026-12-14T13:25:50.934933+05:30'
---
# Weather

Retrieve current weather conditions and multi-day forecasts without requiring an API key, using `curl` or Python HTTP requests against `wttr.in` or the Open-Meteo JSON API. Report only observed values with explicit units and location.

## When to use
- Checking current temperature, precipitation, wind, humidity, or multi-day forecasts for a city, airport code, or lat/lon coordinates.

## When NOT to use
- Historical climate datasets or specialized aviation METAR/TAF filings unless requested from a dedicated source.
- Tasks where the user did not specify a location and none can be confirmed (ask the user for the location first).

## Core rules
1. **Confirm location and units.** Normalize the city name, airport code, or `lat,lon`; respect metric (`?m` / `celsius`) vs imperial (`?u` / `fahrenheit`) if requested.
2. **Use structured endpoints.** Prefer JSON endpoints (`wttr.in/<loc>?format=j1` or Open-Meteo `https://api.open-meteo.com/v1/forecast`) for reliable parsing over ASCII art.
3. **Never guess or extrapolate.** Report only the fields returned by the API; if a forecast day or metric is missing, say so.
4. **Bounded retries.** Max 3 requests (e.g., falling back from `wttr.in` to Open-Meteo geocoding + forecast if `wttr.in` times out).

## Workflow

### 1. Preflight & Location Resolution
- Verify `curl` or Python is available.
- URL-encode spaces in location names (e.g., `New+York` or `San%20Francisco`).

### 2. Query Weather Data
- **Primary (`wttr.in` JSON)**:
  - `curl -fsSL "https://wttr.in/<Location>?format=j1"` (or concise one-line `format=3` for quick checks).
- **Fallback (Open-Meteo)**:
  1. Geocode city: `https://geocoding-api.open-meteo.com/v1/search?name=<City>&count=1`
  2. Fetch forecast: `https://api.open-meteo.com/v1/forecast?latitude=<lat>&longitude=<lon>&current_weather=true&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max&timezone=auto`

### 3. Verify & Format
- Check HTTP 200 and verify the resolved area/country matches the user's intended city (e.g., Portland OR vs Portland ME).
- Present current conditions and requested forecast days with explicit units (°C/°F, km/h or mph, %).

## Approval & safety
- **Read-only**: querying public weather APIs requires no approval and no credentials.
- **Privacy**: do not infer or transmit the user's precise home address if they only gave a city.

## Failure handling
- **Network blocked / timeout**: retry once, then fall back to Open-Meteo (max 3 total attempts); if all fail, report the network/sandbox error.
- **Ambiguous location**: if geocoding returns multiple distinct cities, confirm which one the user meant.

## Report format
- **Location**: resolved city, region/country, and coordinates (if used)
- **Source**: `wttr.in` or `Open-Meteo`
- **Current**: condition, temperature, feels-like, wind, humidity
- **Forecast**: date-by-date high/low, condition, precipitation chance (if requested)

## Examples

**Good**
> Queried `https://wttr.in/Tokyo?format=j1` -> HTTP 200, resolved `Tokyo, Japan`. Reported current 18°C (Partly cloudy, wind 12 km/h NE) and 3-day high/low forecast in °C.

**Bad (do not do this)**
> `wttr.in` timed out, so the agent guessed "Probably around 20°C and sunny" or mixed up °C and °F.

## Quick checklist
- [ ] Location normalized and disambiguated
- [ ] Structured JSON query succeeded (HTTP 200)
- [ ] Units (°C/°F, wind speed) stated explicitly
- [ ] No fabricated or extrapolated weather values
