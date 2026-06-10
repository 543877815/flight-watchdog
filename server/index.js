"use strict";

const express = require("express");
const cors = require("cors");
const path = require("path");

const flightsRouter = require("./routes/flights");
const statsRouter = require("./routes/stats");
const scrapeRouter = require("./routes/scrape");

const app = express();
const PORT = process.env.PORT || 8080;
const WEB_ROOT = path.join(__dirname, "..", "web");

// Middleware
app.use(cors());
app.use(express.json());

// Static files (web dashboard)
app.use(express.static(WEB_ROOT));

// API routes
app.use("/api", flightsRouter);
app.use("/api", statsRouter);
app.use("/api", scrapeRouter);

// Health check
app.get("/api/health", (req, res) => {
  res.json({ status: "ok", time: new Date().toISOString(), uptime: process.uptime() });
});

// SPA fallback: serve index.html for root
app.get("/", (req, res) => {
  res.sendFile(path.join(WEB_ROOT, "index.html"));
});

// Error handling
app.use((err, req, res, _next) => {
  console.error("[server] Error:", err.message);
  res.status(500).json({ error: err.message });
});

app.listen(PORT, "0.0.0.0", () => {
  console.log("");
  console.log("  Flight Price Monitor Server");
  console.log("  ===========================");
  console.log(`  Dashboard:  http://localhost:${PORT}`);
  console.log(`  API:        http://localhost:${PORT}/api/health`);
  console.log(`  Routes:     http://localhost:${PORT}/api/routes`);
  console.log(`  Platforms:  http://localhost:${PORT}/api/platforms`);
  console.log(`  Flights:    http://localhost:${PORT}/api/flights/HKG-MEL`);
  console.log(`  Compare:    http://localhost:${PORT}/api/compare/HKG-MEL`);
  console.log(`  Scrape:     POST http://localhost:${PORT}/api/scrape`);
  console.log("");
});
