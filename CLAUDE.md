# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Flight ticket price monitoring service. Scrapes Chinese OTAs for prices 3x daily, cross-platform comparison with baggage-aware effective pricing, WeChat push via Server酱 + PushPlus.

## Architecture

```
main.py → frontend/ → backend/ → data/
```

- **[`data/`](data/CLAUDE.md)** — Models, SQLite storage, YAML config, city→IATA registry. No internal deps.
- **[`backend/`](backend/CLAUDE.md)** — Collector plugins, analysis engine, notifiers, pipeline orchestrator.
- **[`frontend/`](frontend/CLAUDE.md)** — CLI commands, flight query tool, terminal report previews.
- **[`backend/collectors/`](backend/collectors/CLAUDE.md)** — browser-harness CDP integration, encoding rules, per-platform selectors.
- **[`domain-skills/`](domain-skills/CLAUDE.md)** — Per-platform scraping knowledge base (URL patterns, DOM, anti-scraping).

## Commands

```bash
python main.py --run                         # Full pipeline: scrape → store → push
python main.py --run --no-push               # Scrape + store only
python main.py --quick HKG MEL 2026-09-25    # Ad-hoc Fliggy query
python main.py --report                      # Push report from existing DB data
python main.py --route SHA-BJS               # Query stored flights (booking ref)
python main.py --test-push                   # Test WeChat push channels
python main.py --schedule                    # APScheduler daemon (8:07/13:07/20:07)
```

Python: `d:\anaconda3_2024.06\python.exe` (Mingw32 Python in PATH lacks `requests`/`yaml`).

## Conventions

- **Code belongs in the three layers.** Never create one-off scripts in project root. Use `--quick` for ad-hoc queries.
- **Multi-step tasks → subagents/workflows.** Parallel independent subtasks via Agent/Workflow tools.
- **Encoding**: browser-harness stdin pipe requires pure ASCII harness scripts. Embed strings with `json.dumps()` — this auto-escapes non-ASCII. See `backend/collectors/CLAUDE.md` for details.
