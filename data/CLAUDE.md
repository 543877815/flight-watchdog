# data/ — Data Layer

Models, persistence, configuration, and city-code registry. Zero dependencies on `backend/` or `frontend/`.

## Models (`models.py`)

All dataclasses centralized here:

| Class | Purpose |
|-------|---------|
| `FlightResult` | Standardized flight card (19 fields incl. booking_url, baggage) |
| `RouteConfig` | Route definition with city-name auto-resolution, return_date for round-trips |
| `AppConfig` | Top-level typed config (routes, platforms, notification, alerts, browser, baggage) |
| `NotificationConfig`, `PriceAlert`, `BrowserConfig`, `BaggageConfig`, `PreferencesConfig` | Sub-config groups |

`FlightResult.effective_price(baggage_cost=300)` computes the real cost including checked bag fee.

## Config (`config.py`)

`ConfigManager` loads `config.yaml`, resolves `${ENV_VAR}` substitutions, and auto-resolves city names to IATA codes via `data/cities.py`. Returns a typed `AppConfig`.

Routes in YAML can use plain names or explicit codes:
```yaml
routes:
  - depart: "香港"        # auto-resolved to HKG
    arrive: "墨尔本"       # auto-resolved to MEL
    return_date: "2026-09-28"  # optional, makes it round-trip
  - depart: "上海"
    arrive: "北京"
    depart_code: "SHA"    # explicit override (optional)
    arrive_code: "BJS"
```

## Storage (`storage.py`)

SQLite at `data/flights.db`. WAL mode, foreign keys on. Dedup key: `(platform, flight_no, depart_time, fetched_at)`.

Key functions: `init_db()`, `insert_flights()`, `query_latest()`, `query_flights_for_booking()`, `get_previous_price()`, `get_stats()`, `get_cheapest_with_baggage()`.

## City Registry (`cities.py`)

Maps Chinese city names → IATA 3-letter codes. ~100 cities registered (China + major international). Supports aliases (e.g., "香港", "中国香港" both → HKG).

Key functions:
- `resolve_city(name)` → IATA code
- `resolve_route(dep, arr)` → (dep_code, arr_code, type)
- `is_domestic_route(a, b)` → bool
- `register_city(name, iata, ...)` — runtime registration
- `get_platform_code(platform, iata)` — platform-specific overrides (currently all use standard IATA)

To add a new city: either call `register_city()` at runtime, or add entries to `NAME_TO_IATA` and `IATA_INFO` dicts.
