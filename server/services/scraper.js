"use strict";

const { spawn, execSync } = require("child_process");
const path = require("path");
const { getPythonPath, insertFlights } = require("./database");

const PROJECT_ROOT = path.join(__dirname, "..", "..");

function getAvailablePlatforms() {
  const { spawnSync } = require("child_process");
  const python = module.exports._pythonPath || (() => {
    const { existsSync } = require("fs");
    return existsSync("d:/anaconda3_2024.06/python.exe") ? "d:/anaconda3_2024.06/python.exe" : "python";
  })();
  try {
    const result = spawnSync(python, ["-c",
      "import sys;sys.path.insert(0,'d:/jupyter_notebook/ticket_watchdog');from core.collectors import COLLECTOR_REGISTRY;import json;print(json.dumps(list(COLLECTOR_REGISTRY.keys())))"
    ], { encoding: "utf-8", timeout: 5000 });
    return JSON.parse(result.stdout.trim());
  } catch (e) {
    console.error("[scraper] Failed to get platforms:", e.message);
    return ["fliggy"];
  }
}

function scrapeRoute(depart, arrive, depDate, platform = "fliggy", returnDate = null) {
  return new Promise((resolve, reject) => {
    const python = getPythonPath();
    const startTime = Date.now();

    // Use the existing --quick CLI command
    const args = [
      "main.py", "--quick", depart, arrive, depDate,
    ];
    if (returnDate) {
      args.push("--return", returnDate);
    }

    console.log(`[scraper] Starting: ${platform} ${depart}->${arrive} ${depDate}`);
    console.log(`[scraper] Command: ${python} ${args.join(" ")}`);

    const proc = spawn(python, args, {
      cwd: PROJECT_ROOT,
      stdio: ["pipe", "pipe", "pipe"],
      env: { ...process.env, PYTHONIOENCODING: "utf-8" },
    });

    let stdout = "";
    let stderr = "";

    proc.stdout.on("data", (data) => {
      stdout += data.toString();
    });

    proc.stderr.on("data", (data) => {
      stderr += data.toString();
    });

    proc.on("close", (code) => {
      const durationMs = Date.now() - startTime;
      console.log(`[scraper] Completed in ${durationMs}ms (exit ${code})`);

      if (stderr) {
        console.error(`[scraper] stderr: ${stderr.slice(-500)}`);
      }

      // Parse flights from stdout
      const flights = parseFlightsFromOutput(stdout, platform, depart, arrive);

      if (flights.length > 0) {
        const inserted = insertFlights(flights);
        console.log(`[scraper] Extracted ${flights.length} flights, inserted ${inserted} new`);
      }

      resolve({
        platform,
        depart,
        arrive,
        depDate,
        returnDate,
        flightCount: flights.length,
        flights: flights.slice(0, 10), // return first 10 for display
        url: extractUrl(stdout),
        durationMs,
        exitCode: code,
        error: stderr ? stderr.slice(-300) : null,
      });
    });

    proc.on("error", (err) => {
      console.error(`[scraper] Spawn error:`, err.message);
      reject(err);
    });

    // Timeout after 90 seconds
    setTimeout(() => {
      proc.kill();
      reject(new Error("Scrape timeout (90s)"));
    }, 90000);
  });
}

function parseFlightsFromOutput(stdout, platform, departCode, arriveCode) {
  // Find JSON array in output
  const jsonStart = stdout.lastIndexOf("[");
  const jsonEnd = stdout.lastIndexOf("]");

  if (jsonStart === -1 || jsonEnd === -1 || jsonStart >= jsonEnd) {
    return [];
  }

  try {
    const flights = JSON.parse(stdout.slice(jsonStart, jsonEnd + 1));
    // Enrich with metadata
    const now = new Date().toISOString();
    return flights.map((f) => ({
      ...f,
      platform: f.platform || platform,
      depart_city: f.depart_city || departCode,
      arrive_city: f.arrive_city || arriveCode,
      route_key: `${departCode}-${arriveCode}`,
      fetched_at: f.fetched_at || now,
    }));
  } catch (e) {
    console.error("[scraper] JSON parse error:", e.message);
    return [];
  }
}

function extractUrl(stdout) {
  const match = stdout.match(/URL:\s*(https?:\/\/\S+)/);
  return match ? match[1] : "";
}

module.exports = { scrapeRoute, getAvailablePlatforms };
