# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Flight ticket price monitoring service. Scrapes Chinese OTAs for prices 3x daily, cross-platform comparison with baggage-aware effective pricing, WeChat push via Server酱 + PushPlus.

## Architecture

```
main.py → frontend/ → core/ → data/
```

- **[`data/`](data/CLAUDE.md)** — Models, SQLite storage, YAML config, city→IATA registry. No internal deps.
- **[`core/`](core/CLAUDE.md)** — Collector plugins, analysis engine, notifiers, pipeline orchestrator.
- **[`frontend/`](frontend/CLAUDE.md)** — CLI commands, flight query tool, terminal report previews.
- **[`core/collectors/`](core/collectors/CLAUDE.md)** — browser-harness CDP integration, encoding rules, per-platform selectors.
- **[`domain-skills/`](domain-skills/CLAUDE.md)** — Per-platform scraping knowledge base (URL patterns, DOM, anti-scraping).

## Commands

```bash
python main.py --run                         # Full pipeline: scrape → store → push
python main.py --run --no-push               # Scrape + store only
python main.py --quick HKG MEL 2026-09-25                    # Ad-hoc Fliggy query
python main.py --quick SHA BJS 2026-06-16 --platform tongcheng  # Ad-hoc Tongcheng
python main.py --report                      # Push report from existing DB data
python main.py --route SHA-BJS               # Query stored flights (booking ref)
python main.py --test-push                   # Test WeChat push channels
python main.py --schedule                    # APScheduler daemon (8:07/13:07/20:07)
```

Python for project: `d:\anaconda3_2024.06\python.exe` (Python 3.10).
Python for browser-harness: **3.11+ required** — use standalone `browser-harness` CLI (PyInstaller exe at `~/.local/bin/browser-harness`).

### `--quick` platform flag

```bash
--platform fliggy    # 飞猪 (default)
--platform qunar     # 去哪儿
--platform ctrip     # 携程
--platform tongcheng # 同程 (ly.com)
```

## Conventions

- **Code belongs in the three layers.** Never create one-off scripts in project root. Use `--quick` for ad-hoc queries.
- **Multi-step tasks → subagents/workflows.** Parallel independent subtasks via Agent/Workflow tools.
- **Encoding**: browser-harness stdin pipe requires pure ASCII harness scripts. Embed strings with `json.dumps()` — this auto-escapes non-ASCII. See `core/collectors/CLAUDE.md` for details.

## browser-harness

The [browser-harness](https://github.com/anthropics/browser-harness) CLI connects to the user's running Chrome via CDP. It reads a Python script from stdin and `exec()`s it. All helpers (`new_tab`, `js`, `wait_for_load`, `capture_screenshot`, `cdp`, `http_get`, etc.) are pre-imported.

```bash
# Execute a harness script via stdin pipe:
browser-harness <<'PY'
new_tab("https://example.com")
wait_for_load()
print(page_info())
PY
```

**Key constraints:**
- **Python 3.11+** required. Project uses Python 3.10 (anaconda) for its own code but invokes `browser-harness` CLI as a separate process.
- **stdin pipe encoding**: Non-ASCII characters cause `UnicodeEncodeError: surrogates not allowed`. Always wrap Chinese/Unicode strings in `json.dumps()` before embedding in harness scripts.
- **Daemon auto-starts**: First CLI call starts a background daemon that keeps the CDP WebSocket open. Use `--reload` to restart it.

**Usage in this project:**
- `core/orchestrator.py:_build_harness_script()` — builds harness scripts with `json.dumps()` encoding
- `frontend/cli.py:_run_quick_harness()` — builds and pipes harness scripts for `--quick`
- `core/collectors/base.py` — sets up `browser-harness/src` in sys.path for type resolution

**Exploration**: When adding a new collector, use `browser-harness` directly with temporary harness scripts (not via main.py). Use `new_tab(url)`, `wait_for_load()`, `js(...)`, `capture_screenshot()` to explore. Clean up scripts after the collector is built.
