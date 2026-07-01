"""Flight Data API Server (FastAPI).

Zero external deps beyond FastAPI + uvicorn. Direct imports from data/ and core/.

Usage:
    python server/main.py                    # → http://localhost:8080
    uvicorn server.main:app --port 8080      # production
"""

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from data.storage import log_event as db_log

from data.storage import init_db, query_latest, get_stats, get_connection
from data.config import ConfigManager
from data.models import RouteConfig

scheduler = None
last_run_result = {"time": None, "flights": 0, "status": "never"}
schedule_times = ["08:07", "13:07", "20:07"]  # default

def init_scheduler():
    global scheduler
    if scheduler is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.cron import CronTrigger
        from apscheduler.triggers.interval import IntervalTrigger
        scheduler = BackgroundScheduler()
        for t in schedule_times:
            h, m = t.split(":")
            scheduler.add_job(run_scheduled_scrape, CronTrigger(hour=int(h), minute=int(m)), id=f"scrape_{t}")
        scheduler.add_job(_push_to_subscribers, IntervalTrigger(seconds=60), id="poll_subs")
        scheduler.start()
        db_log("INFO", "system", f"Scheduler started: scrape={schedule_times} poll=60s")
    except Exception as e:
        db_log("WARN", "system", f"Scheduler init failed: {str(e)[:200]}")

def run_scheduled_scrape():
    """Run a full scrape for all configured routes, then push to subscribers."""
    global last_run_result
    db_log("INFO", "scrape", "Scheduled scrape starting")
    try:
        config = ConfigManager().load()
        from core.orchestrator import run_pipeline
        config_dict = {k: getattr(config, k) if hasattr(config, k) else config[k] for k in ['routes', 'platforms', 'date_range', 'browser', 'baggage', 'preferences'] if hasattr(config, k) or k in config}
        result = run_pipeline(config_dict, push=False)
        total = sum(len(v) for v in result.values())
        last_run_result = {"time": datetime.now().isoformat(), "flights": total, "status": "ok"}
        db_log("INFO", "scrape", f"Done: {total} flights")

        # Push to subscribers matching current time
        _push_to_subscribers()
    except Exception as e:
        db_log("ERROR", "scrape", f"Scrape failed: {str(e)[:200]}")
        last_run_result = {"time": datetime.now().isoformat(), "flights": 0, "status": str(e)[:100]}

def _push_to_subscribers():
    """Send personalized push to subscribers whose schedule matches now.
    Only pushes if data was scraped within the last 2 hours (freshness check).
    Use run_scheduled_scrape() to refresh data at cron times (08:07/13:07/20:07).
    """
    now = datetime.now()
    time_str = now.strftime("%H:%M")
    try:
        from data.storage import get_active_subscriptions_for_time, get_subscribers, get_connection
        from datetime import timedelta
        subs = get_active_subscriptions_for_time(time_str)
        if not subs:
            return
        db_log("INFO", "push", f"Poll: {len(subs)} subscriptions match {time_str}")

        # Check data freshness — skip if stale
        fresh_cutoff = (now - timedelta(hours=2)).isoformat()
        subscribers = {s["id"]: s for s in get_subscribers()}
        conn = get_connection()
        pushed = 0
        skipped_stale = 0
        for sub in subs:
            sid = sub["subscriber_id"]
            user = subscribers.get(sid)
            if not user or not user["active"]:
                continue
            rk = sub["route_key"]
            # Freshness check: skip if data > 2h old (wait for next cron scrape)
            latest_ts = conn.execute(
                "SELECT MAX(fetched_at) as ts FROM flight_prices WHERE route_key=?",
                (rk,)
            ).fetchone()
            if not latest_ts or not latest_ts["ts"] or latest_ts["ts"] < fresh_cutoff:
                skipped_stale += 1
                continue
            # Build filtered query for this subscription
            where_parts = ["route_key=?", "length(depart_time)>=16"]
            params = [rk]
            # Time-of-day filters
            if sub.get("depart_time_start"):
                where_parts.append("substr(depart_time,12,5) >= ?")
                params.append(sub["depart_time_start"])
            if sub.get("depart_time_end"):
                where_parts.append("substr(depart_time,12,5) <= ?")
                params.append(sub["depart_time_end"])
            if sub.get("arrive_time_start"):
                where_parts.append("substr(arrive_time,12,5) >= ?")
                params.append(sub["arrive_time_start"])
            if sub.get("arrive_time_end"):
                where_parts.append("substr(arrive_time,12,5) <= ?")
                params.append(sub["arrive_time_end"])
            # Airline filter (comma-separated, LIKE match)
            if sub.get("airline_filter"):
                af = sub["airline_filter"]
                like_parts = " OR ".join(["airline LIKE ?" for _ in af.split(",")])
                where_parts.append(f"({like_parts})")
                params.extend([f"%{x.strip()}%" for x in af.split(",")])
            # Flight number filter
            if sub.get("flight_no_filter"):
                fnf = sub["flight_no_filter"]
                fn_parts = " OR ".join(["flight_no=?" for _ in fnf.split(",")])
                where_parts.append(f"({fn_parts})")
                params.extend([x.strip() for x in fnf.split(",")])
            where = " AND ".join(where_parts)
            rows = conn.execute(f"""
                SELECT platform, airline, flight_no, depart_time, arrive_time,
                       total_price, stops, free_baggage, baggage_weight, booking_url
                FROM flight_prices WHERE {where}
                ORDER BY total_price LIMIT 8
            """, params).fetchall()
            if not rows:
                continue
            # Check price threshold
            if sub["price_threshold"] and rows[0]["total_price"] > sub["price_threshold"]:
                continue
            # Build push message with Chinese city names
            from data.cities import get_city_name
            dep_name = get_city_name(sub.get("depart_code", "")) or rk.split("-")[0]
            arr_name = get_city_name(sub.get("arrive_code", "")) or rk.split("-")[-1]
            route_display = f"{dep_name}→{arr_name}"
            dep_date = rows[0]["depart_time"][:10] if rows[0]["depart_time"] else ""

            # Find key picks
            cheapest_all = rows[0]
            direct_rows = [r for r in rows if r["stops"] == 0]
            bag_rows = [r for r in rows if r["free_baggage"]]
            best_direct = direct_rows[0] if direct_rows else None
            best_bag = bag_rows[0] if bag_rows else None

            # Price range
            prices = [r["total_price"] for r in rows]
            price_range = f"¥{min(prices):.0f} ~ ¥{max(prices):.0f}"

            # Compare with previous push to show trend
            trend_text = ""
            if sub.get("last_pushed_at"):
                prev_rows = conn.execute("""
                    SELECT MIN(total_price) as mi FROM flight_prices
                    WHERE route_key=? AND fetched_at < ?
                    ORDER BY fetched_at DESC LIMIT 1
                """, (rk, sub["last_pushed_at"])).fetchone()
                if prev_rows and prev_rows["mi"] and cheapest_all["total_price"]:
                    prev_min = prev_rows["mi"]
                    curr_min = cheapest_all["total_price"]
                    pct = (curr_min - prev_min) / prev_min * 100
                    if abs(pct) >= 3:
                        arrow = "↓" if pct < 0 else "↑"
                        trend_text = f"\n较上次{arrow}{abs(pct):.0f}%（最低{prev_min:.0f}→{curr_min:.0f}）"

            # Platform name mapping
            pf_names = {"fliggy": "飞猪", "qunar": "去哪儿", "ctrip": "携程", "tongcheng": "同程"}

            # Build compact summary card (double newlines for Server酱 Markdown)
            title = f"✈️ {route_display} {dep_date}"
            content = f"共{len(rows)}班 | {price_range}"

            content += f"\n\n━━━━━━━━━━"
            if best_direct:
                pf = pf_names.get(best_direct['platform'], best_direct['platform'])
                content += f"\n\n🟢 最低直飞 [{pf}]: {best_direct['airline']}{best_direct['flight_no']} ¥{best_direct['total_price']:.0f}"
            pf = pf_names.get(cheapest_all['platform'], cheapest_all['platform'])
            content += f"\n\n🔵 最低价格 [{pf}]: {cheapest_all['airline']}{cheapest_all['flight_no']} ¥{cheapest_all['total_price']:.0f}"
            if best_bag and (cheapest_all.get("free_baggage") != best_bag.get("free_baggage")):
                pf = pf_names.get(best_bag['platform'], best_bag['platform'])
                content += f"\n\n🟡 含行李最低 [{pf}]: {best_bag['airline']}{best_bag['flight_no']} ¥{best_bag['total_price']:.0f}"
            if trend_text:
                content += f"\n\n{trend_text.strip()}"
            # Send via subscriber's key, fallback to global env var
            from core.notifiers.channels import send_notification
            import os
            sc_key = user.get("serverchan_key", "") or os.environ.get("SERVERCHAN_KEY", "")
            pp_token = user.get("pushplus_token", "") or os.environ.get("PUSHPLUS_TOKEN", "")
            send_notification(title, content,
                serverchan_key=sc_key,
                pushplus_token=pp_token,
                fallback=True)
            # Update last_pushed_at
            conn.execute("UPDATE subscriptions SET last_pushed_at=? WHERE id=?",
                         (now.isoformat(), sub["id"]))
            pushed += 1
        conn.commit()
        conn.close()
        if skipped_stale:
            db_log("WARN", "push", f"Skipped {skipped_stale} stale routes at {time_str} — triggering full scrape")
            # Auto-trigger a fresh scrape so next poll has fresh data
            import threading
            t = threading.Thread(target=run_scheduled_scrape, daemon=True)
            t.start()
        if pushed:
            db_log("INFO", "push", f"Sent {pushed} pushes at {time_str} (skipped {skipped_stale} stale)")
    except Exception as e:
        db_log("ERROR", "push", f"Push failed: {str(e)[:200]}")

app = FastAPI(title="Flight Price Monitor", version="1.0")

@app.on_event("startup")
def startup_event():
    db_log("INFO", "system", "Server started")
    init_scheduler()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

WEB_ROOT = PROJECT_ROOT / "web"
init_db()

# ── Static (web dashboard) ────────────────────────────

@app.get("/")
async def root():
    return FileResponse(WEB_ROOT / "index.html")

# Mount static after explicit routes
if WEB_ROOT.exists():
    app.mount("/web", StaticFiles(directory=str(WEB_ROOT)), name="web")


# ── Health ────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"status": "ok", "time": datetime.now().isoformat()}


# ── Routes ────────────────────────────────────────────

@app.get("/api/routes")
def api_routes():
    """Return all known routes: config.yaml + DB-discovered (ad-hoc --quick scrapes)."""
    config = ConfigManager().load()
    result = []
    seen = set()

    for r in config.routes:
        seen.add(r.route_key)
        result.append({
            "key": r.route_key,
            "depart": r.depart, "arrive": r.arrive,
            "departCode": r.depart_code, "arriveCode": r.arrive_code,
            "type": r.type,
        })

    # Merge routes discovered from DB that aren't in config
    conn = get_connection()
    try:
        if seen:
            placeholders = ",".join("?" for _ in seen)
            db_routes = conn.execute(
                f"SELECT DISTINCT route_key, depart_city, arrive_city FROM flight_prices WHERE route_key NOT IN ({placeholders}) ORDER BY route_key",
                list(seen),
            ).fetchall()
        else:
            db_routes = conn.execute(
                "SELECT DISTINCT route_key, depart_city, arrive_city FROM flight_prices ORDER BY route_key"
            ).fetchall()
    finally:
        conn.close()

    from data.cities import get_city_name, is_domestic_route
    for row in db_routes:
        rk = row["route_key"]
        if rk in seen:
            continue
        seen.add(rk)
        dep_code = row["depart_city"]
        arr_code = row["arrive_city"]
        dep_name = get_city_name(dep_code) or dep_code
        arr_name = get_city_name(arr_code) or arr_code
        rt = "domestic" if is_domestic_route(dep_code, arr_code) else "international"
        result.append({
            "key": rk,
            "depart": dep_name, "arrive": arr_name,
            "departCode": dep_code, "arriveCode": arr_code,
            "type": rt,
        })

    return result


# ── Platforms ─────────────────────────────────────────

@app.get("/api/platforms")
def api_platforms():
    from core.collectors import COLLECTOR_REGISTRY
    return list(COLLECTOR_REGISTRY.keys())


# ── Flights ───────────────────────────────────────────

@app.get("/api/flights/{route_key}")
def api_flights(
    route_key: str,
    limit: int = Query(100),
    offset: int = Query(0),
    platform: str = Query(None),
    directOnly: bool = Query(False),
    baggageOnly: bool = Query(False),
    sortBy: str = Query("price"),
    date: str = Query(None),
):
    conn = get_connection()

    if date:
        # Filter by departure date (substr of depart_time field)
        where = "WHERE route_key = ? AND substr(depart_time,1,10) = ? AND length(depart_time)>=16"
        params = [route_key, date]
    else:
        # Latest batch by fetched_at
        batch = conn.execute(
            "SELECT fetched_at FROM flight_prices WHERE route_key=? ORDER BY fetched_at DESC LIMIT 1",
            (route_key,),
        ).fetchone()
        if not batch:
            conn.close()
            return {"routeKey": route_key, "total": 0, "flights": [], "date": date}
        where = "WHERE route_key = ? AND fetched_at = ?"
        params = [route_key, batch["fetched_at"]]

    if platform:
        where += " AND platform = ?"
        params.append(platform)
    if directOnly:
        where += " AND stops = 0 AND flight_no != ''"
    if baggageOnly:
        where += " AND free_baggage = 1"

    sort_map = {
        "price": "total_price ASC",
        "price_desc": "total_price DESC",
        "effective_price": "CASE WHEN free_baggage THEN total_price ELSE total_price + 300 END ASC",
        "depart_time": "depart_time ASC",
        "depart_time_desc": "depart_time DESC",
        "arrive_time": "arrive_time ASC",
        "arrive_time_desc": "arrive_time DESC",
        "airline": "airline ASC",
    }
    order = sort_map.get(sortBy, "total_price ASC")

    total = conn.execute(f"SELECT COUNT(*) as n FROM flight_prices {where}", params).fetchone()["n"]
    flights = conn.execute(
        f"SELECT * FROM flight_prices {where} ORDER BY {order} LIMIT ? OFFSET ?",
        params + [limit, offset],
    ).fetchall()
    conn.close()

    return {
        "routeKey": route_key,
        "total": total,
        "filters": {"platform": platform, "directOnly": directOnly, "baggageOnly": baggageOnly},
        "flights": [dict(f) for f in flights],
    }


# ── Export CSV ────────────────────────────────────────

@app.get("/api/export/{route_key}")
def api_export(route_key: str, date: str = Query(None), platform: str = Query(None),
               directOnly: bool = Query(False), baggageOnly: bool = Query(False)):
    """Export flights as CSV file."""
    import csv, io

    conn = get_connection()

    if date:
        where = "WHERE route_key = ? AND substr(depart_time,1,10) = ? AND length(depart_time)>=16"
        params = [route_key, date]
    else:
        batch = conn.execute(
            "SELECT fetched_at FROM flight_prices WHERE route_key=? ORDER BY fetched_at DESC LIMIT 1",
            (route_key,),
        ).fetchone()
        if not batch:
            conn.close()
            return Response(content="No data found", media_type="text/plain")
        where = "WHERE route_key = ? AND fetched_at = ?"
        params = [route_key, batch["fetched_at"]]

    if platform:
        where += " AND platform = ?"
        params.append(platform)
    if directOnly:
        where += " AND stops = 0 AND flight_no != ''"
    if baggageOnly:
        where += " AND free_baggage = 1"

    flights = conn.execute(
        f"SELECT * FROM flight_prices {where} ORDER BY total_price ASC",
        params,
    ).fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    # UTF-8 BOM for Excel CJK compatibility
    output.write('﻿')
    writer.writerow(['Platform', 'Airline', 'Flight No', 'Depart', 'Arrive', 'Stops',
                      'Price(CNY)', 'Baggage', 'Cabin', 'Booking URL'])
    for f in flights:
        baggage_str = "Yes" if f["free_baggage"] else "No"
        writer.writerow([
            f["platform"] or "",
            f["airline"] or "",
            f["flight_no"] or "",
            f["depart_time"] or "",
            f["arrive_time"] or "",
            f["stops"] if f["stops"] is not None else 0,
            f["total_price"] if f["total_price"] is not None else 0,
            baggage_str,
            f["cabin_class"] or "",
            f["booking_url"] or "",
        ])

    filename = f"{route_key}_{date or 'latest'}.csv"
    return Response(
        content=output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ── Flight Price History ──────────────────────────────

@app.get("/api/flights/{route_key}/history")
def api_flight_history(route_key: str, flight_no: str = Query(...),
                       platform: str = Query("fliggy"), days: int = Query(60)):
    """Return price history for a specific flight over time."""
    conn = get_connection()
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = conn.execute("""
        SELECT fetched_at, total_price, free_baggage, stops, depart_time, arrive_time
        FROM flight_prices
        WHERE route_key=? AND flight_no=? AND platform=? AND fetched_at>=?
        ORDER BY fetched_at ASC
    """, (route_key, flight_no, platform, cutoff)).fetchall()
    conn.close()

    history = [dict(r) for r in rows]
    prices = [r["total_price"] for r in rows] if rows else []
    current = prices[-1] if prices else None

    # Smart recommendation: simple moving average crossover
    recommendation = {"action": "insufficient_data", "label": "Need more data", "color": "gray"}
    if len(prices) >= 5:
        # 5-point SMA (short-term) vs all-data average (long-term)
        short_sma = sum(prices[-5:]) / 5
        long_avg = sum(prices) / len(prices)
        pct_diff = round((short_sma - long_avg) / long_avg * 100, 1)

        hist_min = min(prices)
        near_min = (current / hist_min - 1) * 100 if current and hist_min else 0

        if pct_diff < -3:
            recommendation = {"action": "wait", "label": f"↓ Trending down {abs(pct_diff)}% — Wait", "color": "green"}
        elif pct_diff > 3:
            recommendation = {"action": "buy", "label": f"↑ Trending up {pct_diff}% — Buy soon", "color": "red"}
        elif near_min < 5:
            recommendation = {"action": "good_deal", "label": "Good deal! Near all-time low", "color": "green"}
        else:
            recommendation = {"action": "stable", "label": f"→ Stable ({pct_diff}%) — Buy anytime", "color": "blue"}

    return {
        "flight_no": flight_no,
        "platform": platform,
        "route_key": route_key,
        "history": history,
        "stats": {
            "min": min(prices) if prices else None,
            "max": max(prices) if prices else None,
            "avg": round(sum(prices)/len(prices)) if prices else None,
            "current": current,
            "first": prices[0] if prices else None,
            "change_pct": round((current - prices[0])/prices[0]*100, 1) if current and prices and prices[0] else None,
            "days_tracked": len(set(r["fetched_at"][:10] for r in rows)),
            "samples": len(rows)
        },
        "recommendation": recommendation
    }


# ── Trend ─────────────────────────────────────────────

@app.get("/api/flights/{route_key}/trend")
def api_trend(route_key: str, days: int = Query(30)):
    conn = get_connection()
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    rows = conn.execute("""
        SELECT DATE(fetched_at) as day,
               MIN(total_price) as min_price, AVG(total_price) as avg_price,
               MAX(total_price) as max_price, COUNT(*) as count,
               SUM(CASE WHEN free_baggage THEN 1 ELSE 0 END) as with_baggage,
               SUM(CASE WHEN stops=0 THEN 1 ELSE 0 END) as direct_count
        FROM flight_prices WHERE route_key=? AND fetched_at>=?
        GROUP BY day ORDER BY day
    """, (route_key, cutoff)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Stats ─────────────────────────────────────────────

@app.get("/api/stats/{route_key}")
def api_stats(route_key: str, days: int = Query(30), date: str = Query(None)):
    conn = get_connection()

    if date:
        # Filter by departure date
        where = "WHERE route_key = ? AND substr(depart_time,1,10) = ? AND length(depart_time)>=16"
        params = [route_key, date]
    else:
        # Latest batch
        latest = conn.execute(
            "SELECT fetched_at FROM flight_prices WHERE route_key=? ORDER BY fetched_at DESC LIMIT 1",
            (route_key,),
        ).fetchone()
        if not latest:
            conn.close()
            return {"count": 0, "min_price": None, "avg_price": None, "max_price": None,
                    "with_baggage": 0, "without_baggage": 0, "airlines": []}
        where = "WHERE route_key = ? AND fetched_at = ?"
        params = [route_key, latest["fetched_at"]]

    batch = conn.execute(f"""
        SELECT MIN(total_price) as min_price, AVG(total_price) as avg_price,
               MAX(total_price) as max_price, COUNT(*) as count,
               SUM(CASE WHEN free_baggage THEN 1 ELSE 0 END) as with_baggage,
               SUM(CASE WHEN free_baggage=0 THEN 1 ELSE 0 END) as without_baggage
        FROM flight_prices {where}
    """, params).fetchone()

    airlines = conn.execute(f"""
        SELECT airline, COUNT(*) as count, MIN(total_price) as min_price,
               AVG(total_price) as avg_price
        FROM flight_prices {where} AND airline!=''
        GROUP BY airline ORDER BY count DESC LIMIT 15
    """, params).fetchall()

    latest_update = conn.execute(
        "SELECT MAX(fetched_at) as ts FROM flight_prices WHERE route_key=?",
        (route_key,)
    ).fetchone()

    conn.close()

    result = {**dict(batch), "airlines": [dict(a) for a in airlines]}
    if latest_update and latest_update["ts"]:
        result["latest_update"] = latest_update["ts"]
    return result


# ── Dates ─────────────────────────────────────────────

@app.get("/api/dates/{route_key}")
def api_dates(route_key: str):
    """List available departure dates for a route."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT DISTINCT substr(depart_time,1,10) as date, COUNT(*) as count FROM flight_prices WHERE route_key=? AND length(depart_time)>=16 AND depart_time!='' GROUP BY date ORDER BY date LIMIT 30",
        (route_key,),
    ).fetchall()
    conn.close()
    return [{"date": r["date"], "count": r["count"]} for r in rows]


# ── Compare ───────────────────────────────────────────

@app.get("/api/compare/{route_key}")
def api_compare(route_key: str, date: str = Query(None)):
    conn = get_connection()

    if date:
        where = "WHERE route_key = ? AND substr(depart_time,1,10) = ? AND length(depart_time)>=16"
        params = [route_key, date]
    else:
        latest = conn.execute(
            "SELECT fetched_at FROM flight_prices WHERE route_key=? ORDER BY fetched_at DESC LIMIT 1",
            (route_key,),
        ).fetchone()
        if not latest:
            conn.close()
            return {"platforms": [], "best": None}
        where = "WHERE route_key = ? AND fetched_at = ?"
        params = [route_key, latest["fetched_at"]]

    platforms = conn.execute(f"""
        SELECT platform, COUNT(*) as count, MIN(total_price) as min_price,
               AVG(total_price) as avg_price,
               ROUND(SUM(CASE WHEN free_baggage THEN 1 ELSE 0 END)*100.0/COUNT(*),1) as baggage_rate,
               SUM(CASE WHEN stops=0 THEN 1 ELSE 0 END) as direct_count
        FROM flight_prices {where}
        GROUP BY platform ORDER BY min_price
    """, params).fetchall()
    conn.close()

    pf_list = [dict(p) for p in platforms]
    return {"platforms": pf_list, "best": pf_list[0] if pf_list else None}


# ── Alerts ─────────────────────────────────────────────

@app.get("/api/alerts")
def api_get_alerts():
    from data.storage import get_alerts
    alerts = get_alerts()
    # Enrich with current min price for each route
    enriched = []
    for a in alerts:
        r = dict(a)
        conn = get_connection()
        row = conn.execute(
            "SELECT MIN(total_price) as current_min FROM flight_prices WHERE route_key=? AND length(depart_time)>=16",
            (r["route_key"],)
        ).fetchone()
        conn.close()
        r["current_min"] = row["current_min"] if row else None
        r["triggered"] = r["current_min"] is not None and r["current_min"] <= r["target_price"]
        enriched.append(r)
    return enriched


@app.post("/api/alerts")
def api_add_alert(data: dict):
    route_key = data.get("route_key", "").strip()
    target_price = data.get("target_price", 0)
    drop_pct = data.get("drop_threshold_pct", 10.0)
    if not route_key or not target_price:
        return JSONResponse({"error": "route_key and target_price required"}, 400)
    from data.storage import add_alert
    aid = add_alert(route_key, float(target_price), float(drop_pct))
    return {"success": True, "id": aid}


@app.delete("/api/alerts/{alert_id}")
def api_delete_alert(alert_id: int):
    from data.storage import delete_alert
    delete_alert(alert_id)
    return {"success": True}


# ── Subscribers ────────────────────────────────────────

@app.get("/api/subscribers")
def api_get_subscribers():
    from data.storage import get_subscribers
    return get_subscribers()

@app.post("/api/subscribers")
def api_add_subscriber(data: dict):
    name = data.get("name", "").strip()
    sc_key = data.get("serverchan_key", "").strip()
    pp_token = data.get("pushplus_token", "").strip()
    if not name:
        return JSONResponse({"error": "name required"}, 400)
    from data.storage import add_subscriber
    sid = add_subscriber(name, sc_key, pp_token)
    return {"success": True, "id": sid}

@app.delete("/api/subscribers/{sub_id}")
def api_delete_subscriber(sub_id: int):
    from data.storage import delete_subscriber
    delete_subscriber(sub_id)
    return {"success": True}


# ── Subscriptions ──────────────────────────────────────

@app.get("/api/subscriptions")
def api_get_subscriptions(subscriber_id: int = None):
    from data.storage import get_subscriptions
    return get_subscriptions(subscriber_id)

@app.get("/api/subscribers/{sub_id}/subscriptions")
def api_get_subscriber_subscriptions(sub_id: int):
    from data.storage import get_subscriptions
    return get_subscriptions(sub_id)

@app.post("/api/subscriptions")
def api_add_subscription(data: dict):
    sid = data.get("subscriber_id", 0)
    rk = data.get("route_key", "").strip()
    dc = data.get("depart_code", "").strip()
    ac = data.get("arrive_code", "").strip()
    times = data.get("schedule_times", "08:07,20:07")
    threshold = data.get("price_threshold")
    dep_ts = data.get("depart_time_start", "")
    dep_te = data.get("depart_time_end", "")
    arr_ts = data.get("arrive_time_start", "")
    arr_te = data.get("arrive_time_end", "")
    air_f = data.get("airline_filter", "")
    fn_f = data.get("flight_no_filter", "")
    if not sid or not rk:
        return JSONResponse({"error": "subscriber_id and route_key required"}, 400)
    from data.storage import add_subscription
    sub_id = add_subscription(int(sid), rk, dc, ac, times,
        float(threshold) if threshold else None,
        dep_ts, dep_te, arr_ts, arr_te, air_f, fn_f)
    return {"success": True, "id": sub_id}

@app.delete("/api/subscriptions/{sub_id}")
def api_delete_subscription(sub_id: int):
    from data.storage import delete_subscription
    delete_subscription(sub_id)
    return {"success": True}


# ── Scrape ────────────────────────────────────────────

@app.post("/api/scrape")
def api_scrape(data: dict):
    depart = data.get("depart", "").strip()
    arrive = data.get("arrive", "").strip()
    dep_date = data.get("depDate", "")
    return_date = data.get("returnDate") or None
    platform = data.get("platform", "fliggy")

    if not depart or not arrive or not dep_date:
        return JSONResponse({"error": "Missing fields: depart, arrive, depDate"}, 400)

    from data.cities import resolve_city, get_city_name, is_domestic_route
    from core.collectors import get_collector
    from data.storage import insert_flights
    import subprocess as sp

    dep_code = resolve_city(depart)
    arr_code = resolve_city(arrive)
    route_type = "international" if not is_domestic_route(dep_code, arr_code) else "domestic"
    route_key = f"{dep_code}-{arr_code}"

    collector = get_collector(platform, {})
    if collector is None:
        return JSONResponse({"error": f"Unknown platform: {platform}"}, 400)
    url = collector.build_search_url(RouteConfig(
        depart=get_city_name(dep_code), arrive=get_city_name(arr_code),
        depart_code=dep_code, arrive_code=arr_code,
        type=route_type, travel_date=dep_date, return_date=return_date,
    ))

    extract_js = collector.extract_flights_js()
    start = datetime.now()

    # Build + execute harness script
    harness = _build_harness_script(url, extract_js, platform, dep_code, arr_code, route_key)
    bh = _find_browser_harness()

    try:
        result = sp.run(
            [sys.executable, bh] if bh.endswith(".py") else [bh],
            input=harness, capture_output=True, text=True, timeout=90,
            cwd=str(PROJECT_ROOT), encoding="utf-8",
        )
        flights = _parse_harness_output(result.stdout)
        if flights:
            for f in flights:
                f.setdefault("platform", platform)
                f.setdefault("depart_city", dep_code)
                f.setdefault("arrive_city", arr_code)
                f.setdefault("route_key", route_key)
                f.setdefault("fetched_at", datetime.now().isoformat())
                f.setdefault("airline", ""); f.setdefault("flight_no", "")
                f.setdefault("depart_time", ""); f.setdefault("arrive_time", "")
                f.setdefault("price", 0); f.setdefault("total_price", f.get("price", 0))
                f.setdefault("stops", 0); f.setdefault("free_baggage", False)
                f.setdefault("cabin_class", "经济舱"); f.setdefault("booking_url", "")
                # Compute full datetime: use duration + day_offset for accurate arrival date
                dep_raw = f.get("depart_time", "")
                arr_raw = f.get("arrive_time", "")
                dur_min = f.get("duration_minutes", 0)
                day_off = f.get("day_offset", 0)
                f["depart_time"] = _resolve_datetime(dep_raw, dep_date)
                f["arrive_time"] = _resolve_datetime(arr_raw, dep_date, dep_raw,
                                                      duration_minutes=dur_min,
                                                      explicit_day_offset=day_off)
                # Note: day_offset is only for arrival — departure stays on search date
                # Final correction: ensure arrival > departure (actual resolved values)
                if f["arrive_time"] and f["depart_time"]:
                    try:
                        from datetime import timedelta as _td
                        dep_actual = datetime.strptime(f["depart_time"], "%Y-%m-%d %H:%M")
                        arr_actual = datetime.strptime(f["arrive_time"], "%Y-%m-%d %H:%M")
                        while arr_actual <= dep_actual:
                            arr_actual = arr_actual + _td(days=1)
                        f["arrive_time"] = arr_actual.strftime("%Y-%m-%d %H:%M")
                    except ValueError:
                        pass

            inserted = insert_flights(flights)
            duration = (datetime.now() - start).total_seconds()
            return {
                "success": True, "platform": platform,
                "flightCount": len(flights), "inserted": inserted,
                "durationS": round(duration, 1), "url": url,
                "flights": flights[:10],
            }
        else:
            return {"success": False, "platform": platform,
                    "flightCount": 0, "error": "No flights extracted",
                    "stderr": result.stderr[-300:] if result.stderr else ""}
    except sp.TimeoutExpired:
        return {"success": False, "platform": platform,
                "flightCount": 0, "error": "Timeout (90s)"}
    except Exception as e:
        return {"success": False, "platform": platform,
                "flightCount": 0, "error": str(e)}


def _build_harness_script(url, extract_js, platform, dep_code, arr_code, route_key):
    return f"""
search_url = {json.dumps(url)}
extract_js = {json.dumps(extract_js)}
platform = {json.dumps(platform)}
dep_code = {json.dumps(dep_code)}
arr_code = {json.dumps(arr_code)}
route_key = {json.dumps(route_key)}

tid = new_tab(search_url)
try:
    wait_for_load(timeout=30)
    import time
    time.sleep(10)

    # Phase 1: expand all collapsed flight detail panels
    click_js = '\\n'.join([
        '(function(){{',
        'var btns=document.querySelectorAll(\"[class*=J_Btn_FlightDetail]\");',
        'for(var i=0;i<btns.length;i++){{try{{btns[i].click()}}catch(e){{}}}}',
        'var spans=document.querySelectorAll(\"span\");',
        'for(var j=0;j<spans.length;j++){{',
        'if((spans[j].textContent||\"\").trim()===\"\\\\u822a\\\\u73ed\\\\u8be6\\\\u60c5\"){{',
        'try{{spans[j].click()}}catch(e){{}}}}}}',
        'return \"clicked \"+btns.length+spans.length;',
        '}})()'
    ])
    clicked = js(click_js)
    print("CLICKED:" + str(clicked))

    # Phase 2: wait for XHR responses to populate detail panels
    time.sleep(4)

    # Phase 3: extract all data (including now-visible flight numbers)
    result = js(extract_js)
    import json as _json
    if isinstance(result, str):
        flights = _json.loads(result)
    else:
        flights = result if isinstance(result, list) else []
    now = __import__('datetime').datetime.now().isoformat()
    for f in flights:
        f.setdefault("platform", platform)
        f.setdefault("depart_city", dep_code)
        f.setdefault("arrive_city", arr_code)
        f.setdefault("route_key", route_key)
        f.setdefault("fetched_at", now)
    print(_json.dumps(flights, ensure_ascii=False))
finally:
    cdp("Target.closeTarget", targetId=tid)
"""

def _resolve_datetime(time_str, dep_date, ref_time_str="",
                      duration_minutes=0, explicit_day_offset=0):
    """Convert 'HH:MM' to 'YYYY-MM-DD HH:MM' using departure date + duration.

    Priority:
    1. explicit_day_offset from page (+N天 marker in DOM)
    2. duration_minutes: dep_date + dep_time + duration → exact arrival date
    3. Heuristic: if arr < dep → next day
    4. Final sanity: keep adding days until arrival > departure
    """
    import re
    if not time_str:
        return ""
    m = re.match(r"(\d{2}:\d{2})(?:\+(\d+)天)?", time_str)
    if not m:
        return time_str
    hhmm = m.group(1)
    offset = int(m.group(2)) if m.group(2) else 0

    # Priority 1: explicit day offset from page
    if explicit_day_offset > 0:
        offset = explicit_day_offset
    # Priority 2: compute from duration
    elif duration_minutes > 0 and ref_time_str:
        ref_m = re.match(r"(\d{2}:\d{2})", ref_time_str)
        if ref_m:
            dep_h = int(ref_m.group(1)[:2])
            dep_m = int(ref_m.group(1)[3:])
            dep_total = dep_h * 60 + dep_m
            arr_total = dep_total + duration_minutes
            offset = arr_total // (24 * 60)  # how many days later
    # Priority 3: heuristic
    elif offset == 0 and ref_time_str:
        ref_m = re.match(r"(\d{2}:\d{2})", ref_time_str)
        if ref_m:
            dep_mins = int(ref_m.group(1)[:2]) * 60 + int(ref_m.group(1)[3:])
            arr_mins = int(hhmm[:2]) * 60 + int(hhmm[3:])
            if arr_mins < dep_mins:
                offset = 1

    try:
        from datetime import timedelta
        base = datetime.strptime(dep_date, "%Y-%m-%d")

        actual = base + timedelta(days=offset)
        return actual.strftime("%Y-%m-%d") + " " + hhmm
    except ValueError:
        return dep_date + " " + hhmm

def _find_browser_harness():
    import shutil
    path = shutil.which("browser-harness")
    if path: return path
    for p in [r"D:\jupyter_notebook\browser-harness\src\browser_harness\run.py"]:
        if os.path.exists(p): return p
    return "browser-harness"

def _parse_harness_output(stdout):
    if not stdout: return []
    json_start = stdout.rfind("[")
    json_end = stdout.rfind("]")
    if json_start == -1 or json_end == -1: return []
    try:
        return json.loads(stdout[json_start:json_end + 1])
    except json.JSONDecodeError:
        return []


# ── Logs ────────────────────────────────────────────────

@app.get("/api/logs")
def api_get_logs(limit: int = Query(50), category: str = Query(None), level: str = Query(None)):
    from data.storage import get_event_logs
    return get_event_logs(limit, category, level)


# ── Schedule ────────────────────────────────────────────

@app.get("/api/schedule")
def api_get_schedule():
    global schedule_times, last_run_result
    jobs = []
    if scheduler:
        for job in scheduler.get_jobs():
            jobs.append({"id": job.id, "next_run": job.next_run_time.isoformat() if job.next_run_time else None})
    return {
        "times": schedule_times,
        "jobs": jobs,
        "last_run": last_run_result,
    }

@app.post("/api/schedule/run")
def api_trigger_run():
    """Trigger an immediate scrape run (async)."""
    import threading
    def _run():
        run_scheduled_scrape()
    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return {"success": True, "message": "Scrape started in background"}

@app.post("/api/schedule/times")
def api_update_times(data: dict):
    """Update schedule times."""
    global schedule_times, scheduler
    new_times = data.get("times", [])
    if not new_times:
        return JSONResponse({"error": "times required"}, 400)
    # Restart scheduler with new times
    if scheduler:
        scheduler.remove_all_jobs()
    else:
        init_scheduler()
    schedule_times = new_times
    for t in schedule_times:
        h, m = t.split(":")
        if scheduler:
            scheduler.add_job(run_scheduled_scrape, CronTrigger(hour=int(h), minute=int(m)), id=f"scrape_{t}")
    return {"success": True, "times": schedule_times}

# ── Entry point ───────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()

    print(f"\n  Flight Price Monitor (FastAPI)")
    print(f"  http://localhost:{args.port}")
    print(f"  http://localhost:{args.port}/docs  (OpenAPI)\n")
    init_scheduler()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
