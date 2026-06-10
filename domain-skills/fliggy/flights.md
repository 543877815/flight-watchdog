# Fliggy (sjipiao.fliggy.com) — Flight Search

Field-tested 2026-06-10 against sjipiao.fliggy.com PC web.

---

## TL;DR

**Direct URL navigation works. No login required. No form interaction needed.**

- URL: `https://sjipiao.fliggy.com/flight_search_result.htm?tripType=0&depCity={IATA}&arrCity={IATA}&depDate={YYYY-MM-DD}`
- Prices visible without login
- 120+ flight cards on a typical domestic route
- Flight cards use class `[class*=flight-item]`

## URL Pattern

```
https://sjipiao.fliggy.com/flight_search_result.htm
  ?tripType=0                          (0=one-way, 1=round-trip)
  &depCity={departure IATA code}
  &arrCity={arrival IATA code}
  &depDate={YYYY-MM-DD}
```

IATA codes:
| City | Code |
|------|------|
| Shanghai (all) | SHA |
| Beijing (all) | BJS |
| Guangzhou | CAN |
| Shenzhen | SZX |
| Chengdu | CTU |
| Tokyo | TYO |
| Osaka | OSA |

## Flight Card Data

Each flight card contains these fields (extracted via JS):
- **Airline + flight number**: "南航CZ8900", "东航MU5129"
- **Times**: "11:25" → "13:25"
- **Airports**: "虹桥国际机场T2" → "大兴国际机场"
- **Aircraft**: "中型机 321", "大型机 330"
- **Duration**: "约2小时"
- **On-time rate**: "96.67%"
- **Price**: "¥450" (raw, excl. tax)
- **Discount**: "2.8折"
- **Booking button**: "订票" link

## Baggage

Baggage info is NOT always visible on the list page. Possible locations:
1. Some flights show "含行李" / "免费托运行李" in the card
2. May need to click into detail/booking page for full baggage policy
3. Low-cost carriers (Spring/9 Air) typically show "无免费行李"

## Anti-scraping

- No captcha observed during testing
- Direct URL access works without homepage referrer
- Rate limiting unknown — recommend 5+ second delays between searches
