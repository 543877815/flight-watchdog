"""SQLite 数据库操作层 — 建表、CRUD、历史价格查询。"""

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional


DB_PATH = Path(__file__).resolve().parent / "flights.db"


def _dict_factory(cursor, row):
    """让 sqlite3 返回 dict 而非 tuple。"""
    return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}


def get_connection() -> sqlite3.Connection:
    """获取数据库连接，自动创建 data 目录。"""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = _dict_factory
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """建表（幂等）。"""
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS flight_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            airline TEXT,
            flight_no TEXT NOT NULL,
            flight_key TEXT NOT NULL DEFAULT '',
            depart_city TEXT NOT NULL,
            arrive_city TEXT NOT NULL,
            depart_time TEXT NOT NULL,
            arrive_time TEXT NOT NULL,
            price REAL NOT NULL,
            tax REAL,
            total_price REAL NOT NULL,
            stops INTEGER DEFAULT 0,
            stop_cities TEXT,
            free_baggage INTEGER DEFAULT 0,
            baggage_weight TEXT,
            baggage_detail TEXT,
            cabin_class TEXT DEFAULT '经济舱',
            booking_url TEXT,
            fetched_at TEXT NOT NULL,
            route_key TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_route_time
            ON flight_prices(route_key, fetched_at);
        CREATE INDEX IF NOT EXISTS idx_platform
            ON flight_prices(platform);

        -- Migration: add flight_key column if missing (pre-existing DB)
        -- SQLite can't ADD COLUMN IF NOT EXISTS, so catch the error

        CREATE TABLE IF NOT EXISTS price_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_key TEXT NOT NULL,
            target_price REAL NOT NULL,
            drop_threshold_pct REAL DEFAULT 10.0,
            active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            last_triggered_at TEXT
        );

        CREATE TABLE IF NOT EXISTS event_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            level TEXT NOT NULL DEFAULT 'INFO',
            category TEXT NOT NULL DEFAULT 'system',
            message TEXT NOT NULL,
            detail TEXT DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_event_ts ON event_log(ts);
        CREATE INDEX IF NOT EXISTS idx_event_cat ON event_log(category);

        CREATE TABLE IF NOT EXISTS subscribers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT DEFAULT '',
            serverchan_key TEXT DEFAULT '',
            pushplus_token TEXT DEFAULT '',
            active INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS subscriptions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subscriber_id INTEGER NOT NULL REFERENCES subscribers(id),
            route_key TEXT NOT NULL,
            depart_code TEXT NOT NULL,
            arrive_code TEXT NOT NULL,
            schedule_times TEXT NOT NULL DEFAULT '08:07,20:07',
            price_threshold REAL,
            depart_time_start TEXT DEFAULT '',
            depart_time_end TEXT DEFAULT '',
            arrive_time_start TEXT DEFAULT '',
            arrive_time_end TEXT DEFAULT '',
            airline_filter TEXT DEFAULT '',
            flight_no_filter TEXT DEFAULT '',
            active INTEGER DEFAULT 1,
            last_pushed_at TEXT,
            created_at TEXT NOT NULL
        );
    """)

    # Add flight_key column if it doesn't exist (safe migration)
    try:
        conn.execute("ALTER TABLE flight_prices ADD COLUMN flight_key TEXT NOT NULL DEFAULT ''")
    except sqlite3.OperationalError:
        pass

    # Add subscription filter columns (safe migration for existing DBs)
    for col, col_type in [
        ("depart_time_start", "TEXT DEFAULT ''"),
        ("depart_time_end", "TEXT DEFAULT ''"),
        ("arrive_time_start", "TEXT DEFAULT ''"),
        ("arrive_time_end", "TEXT DEFAULT ''"),
        ("airline_filter", "TEXT DEFAULT ''"),
        ("flight_no_filter", "TEXT DEFAULT ''"),
    ]:
        try:
            conn.execute(f"ALTER TABLE subscriptions ADD COLUMN {col} {col_type}")
        except sqlite3.OperationalError:
            pass

    # Backfill flight_key BEFORE creating unique index (avoid '' collisions)
    conn.execute("""
        UPDATE flight_prices SET flight_key =
            CASE WHEN flight_no != '' THEN flight_no ELSE airline END
        WHERE flight_key = ''
    """)

    # Remove any residual duplicates (keep latest fetched_at)
    conn.execute("""
        DELETE FROM flight_prices WHERE id NOT IN (
            SELECT MAX(id) FROM flight_prices
            WHERE length(depart_time)>=16
            GROUP BY route_key, depart_time, flight_key, platform
        )
    """)

    # Drop old dedup index if it exists
    try:
        conn.execute("DROP INDEX IF EXISTS idx_flight_dedup")
    except sqlite3.OperationalError:
        pass

    # Create new dedup index (now safe — no more duplicates)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_flight_unique
            ON flight_prices(route_key, depart_time, flight_key, platform)
    """)
    conn.commit()
    conn.close()


def insert_flights(flights: list[dict]) -> int:
    """批量插入航班数据。相同唯一键则更新价格和时间。返回实际变更数。"""
    if not flights:
        return 0
    conn = get_connection()
    count = 0
    for f in flights:
        # Composite unique key: route + departure time + flight_no(or airline) + platform
        flight_key = (f.get("flight_no") or "").strip()
        if not flight_key:
            flight_key = (f.get("airline") or "").strip()
        if not flight_key:
            continue  # can't dedup without a key

        try:
            conn.execute("""
                INSERT OR REPLACE INTO flight_prices
                    (platform, airline, flight_no, flight_key,
                     depart_city, arrive_city,
                     depart_time, arrive_time, price, tax, total_price,
                     stops, stop_cities, free_baggage, baggage_weight,
                     baggage_detail, cabin_class, booking_url,
                     fetched_at, route_key)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                f["platform"], f.get("airline"), f["flight_no"], flight_key,
                f["depart_city"], f["arrive_city"],
                f["depart_time"], f["arrive_time"],
                f["price"], f.get("tax"), f["total_price"],
                f.get("stops", 0),
                json.dumps(f.get("stop_cities", []), ensure_ascii=False) if f.get("stop_cities") else None,
                int(f.get("free_baggage", False)),
                f.get("baggage_weight"), f.get("baggage_detail"),
                f.get("cabin_class", "经济舱"), f.get("booking_url"),
                f["fetched_at"], f["route_key"],
            ))
            if conn.execute("SELECT changes()").fetchone()["changes()"] > 0:
                count += 1
        except Exception:
            continue
    conn.commit()
    conn.close()
    return count


def query_latest(route_key: str, limit: int = 30) -> list[dict]:
    """查询某条航线的最新航班数据。"""
    conn = get_connection()
    rows = conn.execute("""
        SELECT * FROM flight_prices
        WHERE route_key = ?
        ORDER BY fetched_at DESC, total_price ASC
        LIMIT ?
    """, (route_key, limit)).fetchall()
    conn.close()
    return rows


def query_price_history(flight_no: str, route_key: str, days: int = 30) -> list[dict]:
    """查询某航班的历史价格（最近N天）。"""
    conn = get_connection()
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    rows = conn.execute("""
        SELECT fetched_at, price, total_price, platform
        FROM flight_prices
        WHERE flight_no = ? AND route_key = ? AND fetched_at >= ?
        ORDER BY fetched_at DESC
    """, (flight_no, route_key, cutoff)).fetchall()
    conn.close()
    return rows


def get_previous_price(flight_no: str, route_key: str, platform: str) -> Optional[float]:
    """获取某航班上一次抓取的总价，用于降价检测。"""
    conn = get_connection()
    row = conn.execute("""
        SELECT total_price FROM flight_prices
        WHERE flight_no = ? AND route_key = ? AND platform = ?
        ORDER BY fetched_at DESC
        LIMIT 1 OFFSET 1
    """, (flight_no, route_key, platform)).fetchone()
    conn.close()
    return row["total_price"] if row else None


def query_flight_detail(flight_id: int) -> Optional[dict]:
    """查询单条航班记录的完整信息（用于下单参考）。"""
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM flight_prices WHERE id = ?", (flight_id,)
    ).fetchone()
    conn.close()
    return row


def query_flights_for_booking(
    route_key: str,
    min_baggage: bool = True,
    max_stops: int = 1,
    sort_by: str = "total_price",
) -> list[dict]:
    """查询适合下单的航班（最新批次）。

    min_baggage: True 时优先返回有免费行李额的航班
    max_stops: 最大经停次数
    """
    conn = get_connection()
    latest_time = conn.execute("""
        SELECT fetched_at FROM flight_prices
        WHERE route_key = ?
        ORDER BY fetched_at DESC LIMIT 1
    """, (route_key,)).fetchone()

    if not latest_time:
        conn.close()
        return []

    rows = conn.execute("""
        SELECT * FROM flight_prices
        WHERE route_key = ?
          AND fetched_at = ?
          AND stops <= ?
        ORDER BY
            CASE WHEN ? AND free_baggage = 0 THEN 1 ELSE 0 END,
            {}
        LIMIT 50
    """.format(sort_by), (route_key, latest_time["fetched_at"], max_stops, min_baggage)).fetchall()
    conn.close()
    return rows


def get_cheapest_with_baggage(route_key: str) -> Optional[dict]:
    """找某航线最新批次中有免费行李额的最低价航班。"""
    conn = get_connection()
    latest_time = conn.execute("""
        SELECT fetched_at FROM flight_prices
        WHERE route_key = ?
        ORDER BY fetched_at DESC LIMIT 1
    """, (route_key,)).fetchone()

    if not latest_time:
        conn.close()
        return None

    row = conn.execute("""
        SELECT * FROM flight_prices
        WHERE route_key = ?
          AND fetched_at = ?
          AND free_baggage = 1
        ORDER BY total_price ASC
        LIMIT 1
    """, (route_key, latest_time["fetched_at"])).fetchone()
    conn.close()
    return row


def get_stats(route_key: str, days: int = 7) -> dict:
    """航线价格统计：最低/最高/平均/当前趋势。"""
    conn = get_connection()
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    rows = conn.execute("""
        SELECT total_price, fetched_at, platform, free_baggage
        FROM flight_prices
        WHERE route_key = ? AND fetched_at >= ?
        ORDER BY total_price ASC
    """, (route_key, cutoff)).fetchall()
    conn.close()
    if not rows:
        return {"count": 0}
    prices = [r["total_price"] for r in rows]
    return {
        "count": len(rows),
        "min_price": min(prices),
        "max_price": max(prices),
        "avg_price": sum(prices) / len(prices),
        "cheapest": rows[0],
        "with_baggage": sum(1 for r in rows if r["free_baggage"]),
        "without_baggage": sum(1 for r in rows if not r["free_baggage"]),
    }


def get_alerts() -> list[dict]:
    """Get all price alerts."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM price_alerts ORDER BY created_at DESC"
    ).fetchall()
    conn.close()
    return rows


def add_alert(route_key: str, target_price: float, drop_threshold_pct: float = 10.0) -> int:
    """Add a price alert. Returns the new alert id."""
    conn = get_connection()
    cursor = conn.execute(
        "INSERT INTO price_alerts (route_key, target_price, drop_threshold_pct, active, created_at) VALUES (?, ?, ?, 1, ?)",
        (route_key, target_price, drop_threshold_pct, datetime.now().isoformat())
    )
    conn.commit()
    aid = cursor.lastrowid
    conn.close()
    return aid


def delete_alert(alert_id: int) -> bool:
    """Delete a price alert by id."""
    conn = get_connection()
    conn.execute("DELETE FROM price_alerts WHERE id=?", (alert_id,))
    conn.commit()
    conn.close()
    return True


def check_alerts(route_key: str, current_min_price: float) -> list[dict]:
    """Check which alerts are triggered. Returns list of triggered alerts."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM price_alerts WHERE route_key=? AND active=1 AND ? <= target_price",
        (route_key, current_min_price)
    ).fetchall()
    now = datetime.now().isoformat()
    for r in rows:
        conn.execute("UPDATE price_alerts SET last_triggered_at=? WHERE id=?", (now, r["id"]))
    conn.commit()
    conn.close()
    return rows


# ── Subscribers ─────────────────────────────────────────

def get_subscribers() -> list[dict]:
    conn = get_connection()
    rows = conn.execute("SELECT * FROM subscribers ORDER BY created_at DESC").fetchall()
    conn.close()
    return rows

def add_subscriber(name: str, serverchan_key: str = "", pushplus_token: str = "") -> int:
    conn = get_connection()
    cursor = conn.execute(
        "INSERT INTO subscribers (name, serverchan_key, pushplus_token, active, created_at) VALUES (?, ?, ?, 1, ?)",
        (name, serverchan_key, pushplus_token, datetime.now().isoformat())
    )
    conn.commit()
    sid = cursor.lastrowid
    conn.close()
    return sid

def delete_subscriber(sub_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM subscriptions WHERE subscriber_id=?", (sub_id,))
    conn.execute("DELETE FROM subscribers WHERE id=?", (sub_id,))
    conn.commit()
    conn.close()


# ── Subscriptions ──────────────────────────────────────

def get_subscriptions(subscriber_id: int = None) -> list[dict]:
    conn = get_connection()
    if subscriber_id:
        rows = conn.execute(
            "SELECT * FROM subscriptions WHERE subscriber_id=? ORDER BY created_at DESC",
            (subscriber_id,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM subscriptions ORDER BY created_at DESC").fetchall()
    conn.close()
    return rows

def add_subscription(subscriber_id: int, route_key: str, depart_code: str,
                     arrive_code: str, schedule_times: str = "08:07,20:07",
                     price_threshold: float = None, depart_time_start: str = "",
                     depart_time_end: str = "", arrive_time_start: str = "",
                     arrive_time_end: str = "", airline_filter: str = "",
                     flight_no_filter: str = "") -> int:
    conn = get_connection()
    cursor = conn.execute(
        "INSERT INTO subscriptions (subscriber_id, route_key, depart_code, arrive_code,"
        " schedule_times, price_threshold, depart_time_start, depart_time_end,"
        " arrive_time_start, arrive_time_end, airline_filter, flight_no_filter,"
        " active, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)",
        (subscriber_id, route_key, depart_code, arrive_code, schedule_times,
         price_threshold, depart_time_start, depart_time_end,
         arrive_time_start, arrive_time_end, airline_filter, flight_no_filter,
         datetime.now().isoformat())
    )
    conn.commit()
    sid = cursor.lastrowid
    conn.close()
    return sid

def delete_subscription(sub_id: int):
    conn = get_connection()
    conn.execute("DELETE FROM subscriptions WHERE id=?", (sub_id,))
    conn.commit()
    conn.close()

def log_event(level: str, category: str, message: str, detail: str = ""):
    """Write an event to the log table. Auto-clean logs older than 7 days."""
    conn = get_connection()
    conn.execute(
        "INSERT INTO event_log (ts, level, category, message, detail) VALUES (?, ?, ?, ?, ?)",
        (datetime.now().isoformat(), level, category, message, detail[:2000] if detail else "")
    )
    conn.execute("DELETE FROM event_log WHERE ts < ?", ((datetime.now() - timedelta(days=7)).isoformat(),))
    conn.commit()
    conn.close()

def get_event_logs(limit: int = 50, category: str = None, level: str = None) -> list[dict]:
    """Query recent event logs with optional filters."""
    conn = get_connection()
    where = []
    params = []
    if category:
        where.append("category=?")
        params.append(category)
    if level:
        where.append("level=?")
        params.append(level)
    sql = "SELECT * FROM event_log"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY ts DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return rows

def get_active_subscriptions_for_time(time_str: str) -> list[dict]:
    """Return active subscriptions whose schedule_times contains the given HH:MM time."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM subscriptions WHERE active=1 AND schedule_times LIKE ?",
        (f"%{time_str}%",)
    ).fetchall()
    conn.close()
    return rows
