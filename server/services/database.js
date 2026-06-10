"use strict";

const path = require("path");
const Database = require("better-sqlite3");

const DB_PATH = path.join(__dirname, "..", "..", "data", "flights.db");

let db;

function getDb() {
  if (!db) {
    db = new Database(DB_PATH);
    db.pragma("journal_mode = WAL");
  }
  return db;
}

/* ── Routes from config ────────────────────────────── */

function runPython(code) {
  const { spawnSync } = require("child_process");
  const python = getPythonPath();
  const result = spawnSync(python, ["-c", code], {
    encoding: "utf-8", timeout: 5000,
    cwd: require("path").join(__dirname, "..", ".."),
  });
  if (result.error) throw result.error;
  if (result.stderr) console.error("[py]", result.stderr.slice(-200));
  return result.stdout.trim();
}

function getRoutes() {
  try {
    const code = [
      "import sys;sys.path.insert(0,r'd:/jupyter_notebook/ticket_watchdog')",
      "from data.config import ConfigManager",
      "c=ConfigManager().load()",
      "import json",
      "routes=[{'key':r.route_key,'depart':r.depart,'arrive':r.arrive,'departCode':r.depart_code,'arriveCode':r.arrive_code,'type':r.type} for r in c.routes]",
      "print(json.dumps(routes,ensure_ascii=False))",
    ].join("\n");
    return JSON.parse(runPython(code));
  } catch (e) {
    console.error("[db] Failed to load routes:", e.message);
    return [];
  }
}

/* ── Flights ───────────────────────────────────────── */

function getFlights(routeKey, options = {}) {
  const conn = getDb();
  const limit = options.limit || 100;
  const offset = options.offset || 0;
  let where = "WHERE route_key = ?";
  const params = [routeKey];

  if (options.platform) {
    where += " AND platform = ?";
    params.push(options.platform);
  }
  if (options.directOnly) {
    where += " AND stops = 0 AND flight_no != ''";
  }
  if (options.baggageOnly) {
    where += " AND free_baggage = 1";
  }
  if (options.minPrice != null) {
    where += " AND total_price >= ?";
    params.push(options.minPrice);
  }
  if (options.maxPrice != null) {
    where += " AND total_price <= ?";
    params.push(options.maxPrice);
  }

  const sortMap = {
    price: "total_price ASC",
    effective_price: "CASE WHEN free_baggage THEN total_price ELSE total_price + 300 END ASC",
    depart_time: "depart_time ASC",
    airline: "airline ASC",
  };
  const orderBy = sortMap[options.sortBy] || "total_price ASC";

  // Get latest batch
  const latest = conn
    .prepare("SELECT fetched_at FROM flight_prices WHERE route_key = ? ORDER BY fetched_at DESC LIMIT 1")
    .get(routeKey);
  if (!latest) return { flights: [], total: 0 };

  where += " AND fetched_at = ?";
  params.push(latest.fetched_at);

  const flights = conn
    .prepare(`SELECT * FROM flight_prices ${where} ORDER BY ${orderBy} LIMIT ? OFFSET ?`)
    .all(...params, limit, offset);

  const total = conn
    .prepare(`SELECT COUNT(*) as n FROM flight_prices ${where}`)
    .get(...params).n;

  return { flights, total };
}

/* ── Trend ─────────────────────────────────────────── */

function getFlightTrend(routeKey, days = 30) {
  const conn = getDb();
  const cutoff = new Date();
  cutoff.setDate(cutoff.getDate() - days);
  const cutoffStr = cutoff.toISOString().split("T")[0];

  return conn
    .prepare(
      `SELECT DATE(fetched_at) as day,
              MIN(total_price) as min_price,
              AVG(total_price) as avg_price,
              MAX(total_price) as max_price,
              COUNT(*) as count,
              SUM(CASE WHEN free_baggage THEN 1 ELSE 0 END) as with_baggage,
              SUM(CASE WHEN stops=0 THEN 1 ELSE 0 END) as direct_count
       FROM flight_prices
       WHERE route_key = ? AND fetched_at >= ?
       GROUP BY day
       ORDER BY day`
    )
    .all(routeKey, cutoffStr);
}

/* ── Stats ─────────────────────────────────────────── */

function getStats(routeKey, days = 30) {
  const conn = getDb();
  const cutoff = new Date();
  cutoff.setDate(cutoff.getDate() - days);
  const cutoffStr = cutoff.toISOString().split("T")[0];

  const latest = conn
    .prepare("SELECT fetched_at FROM flight_prices WHERE route_key = ? ORDER BY fetched_at DESC LIMIT 1")
    .get(routeKey);

  if (!latest) {
    return { count: 0, min_price: null, avg_price: null, max_price: null,
             with_baggage: 0, without_baggage: 0, airlines: [] };
  }

  const batch = conn
    .prepare(
      `SELECT MIN(total_price) as min_price, AVG(total_price) as avg_price,
              MAX(total_price) as max_price, COUNT(*) as count,
              SUM(CASE WHEN free_baggage THEN 1 ELSE 0 END) as with_baggage,
              SUM(CASE WHEN free_baggage=0 THEN 1 ELSE 0 END) as without_baggage
       FROM flight_prices
       WHERE route_key = ? AND fetched_at = ?`
    )
    .get(routeKey, latest.fetched_at);

  const airlines = conn
    .prepare(
      `SELECT airline, COUNT(*) as count, MIN(total_price) as min_price,
              AVG(total_price) as avg_price
       FROM flight_prices
       WHERE route_key = ? AND fetched_at = ? AND airline != ''
       GROUP BY airline
       ORDER BY count DESC LIMIT 15`
    )
    .all(routeKey, latest.fetched_at);

  return { ...batch, airlines };
}

/* ── Cross-platform compare ────────────────────────── */

function getCompare(routeKey) {
  const conn = getDb();

  const latest = conn
    .prepare("SELECT fetched_at FROM flight_prices WHERE route_key = ? ORDER BY fetched_at DESC LIMIT 1")
    .get(routeKey);
  if (!latest) return { platforms: [], best: null };

  const platforms = conn
    .prepare(
      `SELECT platform, COUNT(*) as count, MIN(total_price) as min_price,
              AVG(total_price) as avg_price,
              ROUND(SUM(CASE WHEN free_baggage THEN 1 ELSE 0 END) * 100.0 / COUNT(*), 1) as baggage_rate,
              SUM(CASE WHEN stops=0 THEN 1 ELSE 0 END) as direct_count
       FROM flight_prices
       WHERE route_key = ? AND fetched_at = ?
       GROUP BY platform
       ORDER BY min_price`
    )
    .all(routeKey, latest.fetched_at);

  const best = platforms.length > 0 ? platforms[0] : null;

  return { platforms, best };
}

/* ── Insert flights ────────────────────────────────── */

function insertFlights(flights) {
  if (!flights || flights.length === 0) return 0;
  const conn = getDb();
  const stmt = conn.prepare(
    `INSERT OR IGNORE INTO flight_prices
       (platform, airline, flight_no, depart_city, arrive_city,
        depart_time, arrive_time, price, tax, total_price,
        stops, stop_cities, free_baggage, baggage_weight,
        baggage_detail, cabin_class, booking_url, fetched_at, route_key)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  );

  let count = 0;
  const insertMany = conn.transaction((items) => {
    for (const f of items) {
      const result = stmt.run(
        f.platform || "",
        f.airline || "",
        f.flight_no || "",
        f.depart_city || "",
        f.arrive_city || "",
        f.depart_time || "",
        f.arrive_time || "",
        f.price || 0,
        f.tax || null,
        f.total_price || f.price || 0,
        f.stops || 0,
        f.stop_cities ? JSON.stringify(f.stop_cities) : null,
        f.free_baggage ? 1 : 0,
        f.baggage_weight || "",
        f.baggage_detail || "",
        f.cabin_class || "经济舱",
        f.booking_url || "",
        f.fetched_at || new Date().toISOString(),
        f.route_key || ""
      );
      if (result.changes > 0) count++;
    }
  });

  insertMany(flights);
  return count;
}

/* ── Helpers ───────────────────────────────────────── */

function getPythonPath() {
  const { existsSync } = require("fs");
  const anacondaPath = "d:/anaconda3_2024.06/python.exe";
  if (existsSync(anacondaPath)) return anacondaPath;
  return "python";
}

module.exports = {
  getRoutes, getFlights, getFlightTrend, getStats, getCompare, insertFlights, getPythonPath,
};
