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
python main.py --report                 # Generate + push report from existing DB data
python main.py --test-push              # Test WeChat push channels
python main.py --route SHA-BJS          # Query latest flights for a route (booking reference)
python main.py --schedule               # Start APScheduler daemon (8:07/13:07/20:07)
```

Use the Anaconda Python at `d:\anaconda3_2024.06\python.exe` — the Mingw32 Python in PATH lacks `requests` and `yaml`.

## Plugin auto-discovery

Adding a new OTA platform requires only two steps:

1. Create `backend/collectors/<platform>.py` with a class that subclasses `BaseCollector` and sets `platform = "<name>"`.
2. Add the platform name to `config.yaml` → `platforms:` list.

`backend/collectors/__init__.py` scans the package on import and registers all `BaseCollector` subclasses into `COLLECTOR_REGISTRY`. No manual wiring needed.

## browser-harness integration

The project drives [browser-harness](D:\jupyter_notebook\browser-harness) (CDP-based Chrome automation) via subprocess. Each `BaseCollector` subclass provides:
- `build_search_url(route)` → constructs the OTA's search URL
- `extract_flights_js()` → returns JS code (string) executed in-browser to extract flight cards

The `_build_harness_script()` in `backend/orchestrator.py` wraps these into a self-contained Python script piped to the browser-harness CLI. The JS must return `JSON.stringify([...])` of flight objects.

**Critical:** All Chinese characters in `extract_flights_js()` JS code MUST use unicode escapes (`上海`). Literal CJK characters cause `UnicodeEncodeError` / surrogate errors when piped through the browser-harness CLI's `exec(code, globals())`. The fliggy collector is verified working with this pattern — use it as a reference.

When writing the harness script to a temp file, use BOM-free UTF-8: `[System.IO.File]::WriteAllText(path, script, [System.Text.UTF8Encoding]::new($false))`.

The browser-harness daemon auto-starts on first CLI call. Avoid `--reload` as it kills the daemon and may fail to reconnect to Chrome.

## Database

SQLite at `data/flights.db` (gitignored). Schema in `data/storage.py` → `init_db()`. Key query functions:
- `insert_flights()` — batch insert with dedup on `(platform, flight_no, depart_time, fetched_at)`
- `query_latest()` — latest batch for a route, ordered by price
- `query_flights_for_booking()` — latest batch filtered by baggage preference + max stops
- `get_previous_price()` — for change detection (looks at second-most-recent batch)
- `get_stats()` — 7-day min/avg/max/count with baggage breakdown

## Effective price model

The core insight: a cheap flight without free checked baggage costs more than it appears. `backend/analyzers/scorer.py` computes:

```
effective_price = total_price if free_baggage else total_price + baggage_cost_estimate (default ¥300)
```

The daily report table and `top_picks()` both sort by effective price. Flights where effective ≠ total are flagged with ⚠️ in reports.

## Fliggy scraper (only verified platform)

Direct URL pattern — no login or form interaction needed:
```
https://sjipiao.fliggy.com/flight_search_result.htm?tripType=0&depCity=SHA&arrCity=BJS&depDate=2026-06-15
```

Selector: `[class*=flight-item]` → 120+ cards per search. Qunar and Ctrip have untested scrapers; Tongcheng is a skeleton.

## Config

`config.yaml` with `${ENV_VAR}` substitution. `data/config.py` → `ConfigManager.load()` returns a typed `AppConfig` dataclass. Environment variables: `SERVERCHAN_KEY`, `PUSHPLUS_TOKEN`.

## Dependencies

`pyyaml`, `requests`, `apscheduler` (optional, for `--schedule`). Listed in `requirements.txt`.
