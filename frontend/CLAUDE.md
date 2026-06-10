# frontend/ — User-Facing Layer

CLI, query tools, and terminal report previews. Depends on `backend/` and `data/`.

## CLI (`cli.py`)

All command-line parsing and routing. `main.py` is a thin entry point that calls `frontend.cli.main()`.

```bash
python main.py --run                    # Full pipeline: scrape → store → push
python main.py --run --no-push          # Scrape + store only
python main.py --quick HKG MEL 2026-09-25            # Ad-hoc Fliggy query
python main.py --quick SHA TYO 2026-06-20 --return 2026-06-27  # Round-trip
python main.py --report                 # Generate + push report from DB data
python main.py --test-push              # Test WeChat push channels
python main.py --route SHA-BJS          # Query stored flights (booking ref)
python main.py --schedule               # Start APScheduler daemon
```

### `--quick` command

Accepts city names (Chinese or IATA) + dates. Auto-resolves codes, builds URL, invokes browser-harness, and prints a formatted table. No config.yaml changes needed.

Implementation: `cmd_quick()` builds a RouteConfig, gets the Fliggy URL, generates a harness script with `json.dumps()` for encoding safety, pipes to browser-harness, parses JSON output, and calls `_print_quick_table()`.

## Query (`query.py`)

Programmatic flight lookup for booking decisions:
- `query_flights(route_key, min_baggage, max_price, max_stops, sort_by, limit)` — filtered search
- `query_cheapest_with_baggage(route_key)` — best deal with free checked bag
- `format_query_result(flights)` — human-readable text output

Can be used as a standalone script: `python frontend/query.py SHA-BJS`

## Reports (`reports.py`)

Terminal preview of daily/weekly reports (same data that gets pushed to WeChat):
- `show_daily_report(route_key)` — Markdown table + booking links + top picks + stats
- `show_weekly_summary(route_key)` — 7-day aggregation

Standalone: `python frontend/reports.py SHA-BJS [--weekly]`
