# backend/ — Business Logic Layer

Collectors, analyzers, notifiers, and the pipeline orchestrator.

## Directory map

```
backend/
├── collectors/     # browser-harness CDP scripts per OTA platform
├── analyzers/      # cross-platform comparison + baggage scoring
├── notifiers/      # WeChat push (ServerChan + PushPlus dual channel)
└── orchestrator.py # Pipeline: collectors → analyzers → storage → notifiers
```

## Plugin Auto-Discovery

`backend/collectors/__init__.py` scans the package on import. Any module with a `BaseCollector` subclass that has `platform = "<name>"` is auto-registered into `COLLECTOR_REGISTRY`. Adding a new platform:

1. Create `backend/collectors/<name>.py` with a class extending `BaseCollector`
2. Set `platform = "<name>"` on the class
3. Implement `build_search_url(route)` and `extract_flights_js()`
4. Add `<name>` to `platforms:` in `config.yaml`

No manual wiring. The orchestrator reads `COLLECTOR_REGISTRY` at runtime.

## Analyzers

- `comparator.py` — `sort_by_effective_price()` (baggage-aware), `detect_price_changes()` (vs previous batch)
- `scorer.py` — `score_baggage_value()`, `effective_price()`, `top_picks()` (composite: price 60% + baggage 25% + stops/timing 15%), `format_flight_for_order()`

The core pricing model: `effective_price = total_price if free_baggage else total_price + 300` (checked bag cost estimate).

## Notifiers

- `channels.py` — HTTP calls to Server酱 (`sctapi.ftqq.com`) and PushPlus (`pushplus.plus`). `send_notification()` with automatic fallback.
- `templates.py` — Markdown report rendering. `build_daily_report()` generates the full daily push content. `build_flight_table()` sorts by effective_price and flags no-baggage flights.

## Orchestrator (`orchestrator.py`)

`Pipeline.run(push=True)` executes the full flow:
1. For each route × each platform in config: build harness script, pipe to browser-harness CLI via subprocess
2. Collect JSON output, enrich with metadata
3. Insert into SQLite
4. Optionally generate and push report

`_build_harness_script()` wraps the collector's URL + extract JS into a self-contained Python script. Uses `json.dumps()` to safely embed the extraction JS (handles non-ASCII escaping).

## See also

- `backend/collectors/CLAUDE.md` — browser-harness integration, encoding rules, per-platform details
