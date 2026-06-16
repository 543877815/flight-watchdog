# core/collectors/ — Browser Automation Collectors

Each collector drives [browser-harness](../../../browser-harness) (CDP-based Chrome automation) to scrape flight data from OTA websites.

## BaseCollector contract

Subclasses must implement:
- `platform` — class attribute, e.g. `"fliggy"`
- `build_search_url(route: RouteConfig) -> str` — constructs the OTA search URL
- `extract_flights_js() -> str` — returns JS code that executes in-browser and calls `JSON.stringify([...])`

## browser-harness integration

The orchestrator's `_build_harness_script()` wraps collector output into a self-contained Python script and pipes it to the browser-harness CLI via subprocess. The CLI reads stdin, calls `exec(code, globals())`, and the script uses helpers (`new_tab()`, `wait_for_load()`, `js()`, `capture_screenshot()`, `cdp()`) to drive Chrome.

Browser-harness connects to the user's existing Chrome instance (shares cookies/login state). The daemon auto-starts on first CLI call. Avoid `--reload`.

## Encoding: the stdin pipe problem

The browser-harness CLI reads a Python script from stdin and `exec()`s it. **Non-ASCII characters in the stdin stream cause `UnicodeEncodeError: surrogates not allowed`.**

The fix is two-layer:
1. **Collector JS** (`extract_flights_js()` return value): Can contain literal Chinese. `_build_harness_script()` wraps it with `json.dumps()` which escapes non-ASCII to `\uXXXX` automatically.
2. **Harness script body**: Must be pure ASCII. Use `json.dumps()` for all string embeddings.

When testing directly (without the orchestrator), always use `json.dumps()` to embed the extraction JS. Never embed Chinese literals in a harness script.

## Fliggy — verified working (domestic + international)

**URL**: Unified path for ALL routes. **Do NOT use `/ie/`** — it 404s in CDP context.
```
https://sjipiao.fliggy.com/flight_search_result.htm?tripType=0&depCity={IATA}&arrCity={IATA}&depDate={YYYY-MM-DD}
```
- International: optionally add `&depCityName={URL-encoded-CN}&arrCityName={URL-encoded-CN}`
- Round-trip: `tripType=1` + `&arrDate={YYYY-MM-DD}`

**DOM selectors** — Fliggy uses different CSS conventions per route type:
| Route | Selector | Format |
|-------|----------|--------|
| Domestic | `[class*=flight-item]` | hyphenated kebab-case |
| International | `[class*=J_FlightItem]` | camelCase PascalCase |

The extraction JS tries: `J_FlightItem` → `flightItem` → `flight-item` → text-based fallback.

**Price formats**:
- Domestic: `¥580` (symbol + digits)
- International: `含税￥4664` (含税 prefix + symbol + digits)

Extraction handles both with fallback regex.

**Test results**:
| Route | Date | Cards |
|-------|------|-------|
| SHA→BJS (domestic) | 2026-06-15 | 122 |
| HKG→MEL (international) | 2026-09-25 | 50 extracted / 97 on page |

## Qunar, Ctrip, Tongcheng

**Qunar / Ctrip**: Not yet verified against live pages. Use the same `json.dumps()` encoding strategy. See `domain-skills/` for per-platform exploration notes.

**Tongcheng (ly.com)**: Verified 2026-06-16 (SHA→BJS). Nuxt.js SSR with anti-bot (jy.17u.cn recaptcha). Primary data from `window.__NUXT__.state.book1.flightLists[]`. SSR provides 1 preview flight; client-side API calls may be blocked in CDP context. DOM `.flight-item` fallback available.
