# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project overview

Flight ticket price monitoring subscription service. Scrapes Chinese OTAs (Fliggy, Qunar, Ctrip, Tongcheng) for flight prices 3x daily, compares across platforms with baggage-aware effective pricing, and pushes Markdown reports via WeChat (Server酱 + PushPlus dual channel).

## Architecture: three-layer

```
main.py → frontend/ → backend/ → data/
```

- **`data/`** — Models (`FlightResult`, `RouteConfig`, `AppConfig`), SQLite storage, YAML config loading. No dependencies on other project modules.
- **`backend/`** — Business logic: collector plugins (browser-harness CDP scripts), analysis engine (sorting, baggage scoring, change detection), notifier channels, and the `Pipeline` orchestrator.
- **`frontend/`** — User-facing: CLI arg parsing, flight query tool, terminal report previews.

Key data flow: `Pipeline.run()` → `_run_collector()` per platform×route → `insert_flights()` → `build_daily_report()` → `send_notification()`.

## Commands

```bash
python main.py --run                    # Full pipeline: scrape → store → push
python main.py --run --no-push          # Scrape + store only (no WeChat push)
python main.py --quick HKG MEL 2026-09-25            # Quick Fliggy query (ad-hoc)
python main.py --quick SHA TYO 2026-06-20 --return 2026-06-27  # Round-trip
python main.py --report                 # Generate + push report from existing DB data
python main.py --test-push              # Test WeChat push channels
python main.py --route SHA-BJS          # Query latest flights for a route (booking reference)
python main.py --schedule               # Start APScheduler daemon (8:07/13:07/20:07)
```

Use the Anaconda Python at `d:\anaconda3_2024.06\python.exe` — the Mingw32 Python in PATH lacks `requests` and `yaml`.

## Development conventions

**Code belongs in the three layers.** Never create one-off scripts in the project root. Every new capability must be integrated:
- Data: `data/` (models, storage, config, city registry)
- Logic: `backend/` (collectors, analyzers, notifiers, orchestrator)
- UI: `frontend/` (CLI commands, query tools, report rendering)

When exploring a new platform or debugging: use `python main.py --quick` (which routes through `frontend/cli.py` → `backend/collectors/`). Do NOT create standalone test scripts.

**Use superpowers (subagents/workflows) for multi-step tasks.** When a task involves 2+ independent subtasks, spawn subagents in parallel. Use the Workflow tool for structured multi-phase work. Ad-hoc single-step fixes should stay inline.

## Plugin auto-discovery

Adding a new OTA platform requires only two steps:

1. Create `backend/collectors/<platform>.py` with a class that subclasses `BaseCollector` and sets `platform = "<name>"`.
2. Add the platform name to `config.yaml` → `platforms:` list.

`backend/collectors/__init__.py` scans the package on import and registers all `BaseCollector` subclasses into `COLLECTOR_REGISTRY`. No manual wiring needed.

## browser-harness integration

The project drives [browser-harness](D:\jupyter_notebook\browser-harness) (CDP-based Chrome automation) via subprocess. Each `BaseCollector` subclass provides:
- `build_search_url(route)` → constructs the OTA's search URL
- `extract_flights_js()` → returns JS code executed in-browser to extract flight cards

The `_build_harness_script()` in `backend/orchestrator.py` embeds these into a harness script piped to the browser-harness CLI. The JS must return `JSON.stringify([...])`.

### Encoding: the stdin pipe problem

The browser-harness CLI reads a Python script from stdin and `exec()`s it. **Non-ASCII characters in the stdin stream cause `UnicodeEncodeError: surrogates not allowed`.** The fix is two-layer:

1. **Collector JS** (`extract_flights_js()`): Can contain literal Chinese for readability. The orchestrator wraps it with `json.dumps()` which escapes non-ASCII to `\uXXXX`.
2. **Harness script itself**: Must be pure ASCII. Use `json.dumps()` for embedding strings.

The browser-harness daemon auto-starts on first CLI call, connecting to the user's Chrome (sharing cookies). Avoid `--reload`.

**CDP-navigated pages lack normal Referer headers.** Fliggy's `/ie/` path rejects CDP requests with 404. Use the standard path instead.

## Database

SQLite at `data/flights.db` (gitignored). Schema in `data/storage.py` → `init_db()`. Key query functions:
- `insert_flights()` — batch insert with dedup
- `query_latest()` — latest batch for a route, ordered by price
- `query_flights_for_booking()` — filtered by baggage + max stops
- `get_previous_price()` — change detection
- `get_stats()` — 7-day summary

## Effective price model

`backend/analyzers/scorer.py`: `effective_price = total_price if free_baggage else total_price + baggage_cost_estimate (default 300)`. Reports sort by effective price.

## Fliggy scraper (verified: domestic + international)

Direct URL — unified path for ALL routes (do NOT use `/ie/`):
```
https://sjipiao.fliggy.com/flight_search_result.htm?tripType=0&depCity={IATA}&arrCity={IATA}&depDate={YYYY-MM-DD}
```

### DOM selectors differ by route type

| Route | Selector | Format |
|-------|----------|--------|
| Domestic | `[class*=flight-item]` | hyphenated |
| International | `[class*=J_FlightItem]` | camelCase |

`extract_flights_js()` tries all selectors + text-based fallback. Also handles both price formats: `¥580` (domestic) and `含税￥4664` (international).

### Test results
| Route | Date | Extracted |
|-------|------|-----------|
| SHA→BJS | 2026-06-15 | 122 |
| HKG→MEL | 2026-09-25 | 50 (97 on page) |

## Config

`config.yaml` with `${ENV_VAR}` substitution. `data/config.py` → `ConfigManager.load()` returns a typed `AppConfig` dataclass. Environment variables: `SERVERCHAN_KEY`, `PUSHPLUS_TOKEN`.

## Dependencies

`pyyaml`, `requests`, `apscheduler` (optional, for `--schedule`). Listed in `requirements.txt`.
