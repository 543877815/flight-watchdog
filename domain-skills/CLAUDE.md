# domain-skills/ — Platform Knowledge Base

Per-platform scraping notes: URL templates, DOM selectors, anti-scraping traps, and verified extraction patterns.

Each platform has its own markdown file documenting field-tested findings. These are reference docs for developing and maintaining the corresponding `backend/collectors/<platform>.py`.

## Index

| Platform | Doc | Collector | Status |
|----------|-----|-----------|--------|
| Fliggy (飞猪) | `fliggy/flights.md` | `backend/collectors/fliggy.py` | Verified: domestic + international |
| Qunar (去哪儿) | `qunar/flights.md` | `backend/collectors/qunar.py` | Not yet verified against live page |
| Ctrip (携程) | `ctrip/flights.md` | `backend/collectors/ctrip.py` | Not yet verified against live page |
| Ly.com (同程) | — | `backend/collectors/tongcheng.py` | Skeleton only |

## What each doc should record

- Search URL template with parameter descriptions
- IATA / platform-specific city code systems
- DOM selectors for flight cards, prices, times, baggage, booking links
- Page load strategy (SSR vs XHR, wait times, network idle checks)
- Anti-scraping traps (login redirects, captcha, price placeholders, rate limits)
- Verified extraction JS patterns or gotchas
- Differences between domestic vs international routes

## Adding a new platform

1. Explore the site manually in Chrome (user's logged-in browser)
2. Document findings in a new `domain-skills/<platform>/flights.md`
3. Implement `backend/collectors/<platform>.py` following the BaseCollector contract
4. Test via `python main.py --quick <dep> <arr> <date>`
